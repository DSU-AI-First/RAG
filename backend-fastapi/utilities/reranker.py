"""Rerank retrieved chunks: Vertex AI ranking API on Cloud Run, local cross-encoder otherwise."""

from functools import lru_cache

import requests

from utilities.llm import google_token, use_gemini

VERTEX_RERANKER = "semantic-ranker-default@latest"
LOCAL_RERANKER = "BAAI/bge-reranker-v2-m3"
RERANKER_MODEL = VERTEX_RERANKER if use_gemini() else LOCAL_RERANKER
RANK_URL = (
    "https://discoveryengine.googleapis.com/v1/projects/{project}"
    "/locations/global/rankingConfigs/default_ranking_config:rank"
)


@lru_cache(maxsize=1)
def _cross_encoder():
    """Load the local model once, only when it is actually used."""
    from sentence_transformers import CrossEncoder

    return CrossEncoder(LOCAL_RERANKER)


def _scores(query: str, texts: list[str]) -> list[float]:
    """Relevance score for each text, in input order."""
    if not use_gemini():
        return [float(score) for score in _cross_encoder().predict([(query, text) for text in texts])]
    token, project = google_token()
    response = requests.post(
        RANK_URL.format(project=project),
        headers={"Authorization": f"Bearer {token}", "X-Goog-User-Project": project},
        json={
            "model": VERTEX_RERANKER,
            "query": query,
            "records": [{"id": str(index), "content": text} for index, text in enumerate(texts)],
            "topN": len(texts),
        },
        timeout=60,
    )
    response.raise_for_status()
    scores = [0.0] * len(texts)
    for record in response.json().get("records", []):
        scores[int(record["id"])] = float(record.get("score", 0.0))
    return scores


def rerank(query, results, top_n=5):
    scores = _scores(query, [result["metadata"]["text"] for result in results])
    ranked = sorted(zip(results, scores), key=lambda pair: pair[1], reverse=True)
    return [{**result, "rerank_score": score} for result, score in ranked[:top_n]]
