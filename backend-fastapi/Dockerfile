# RAG API image for Cloud Run. Embeddings and chat run on hosted models, so the local
# sentence-transformers stack (only used by the research reranker) is left out to keep it small.
FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PINECONE_TEXT_CACHE_DIR=/srv/.cache/pinecone_text
COPY requirements.txt .
RUN grep -v '^sentence-transformers' requirements.txt > /tmp/requirements.txt \
    && pip install --no-cache-dir -r /tmp/requirements.txt
# Download the BM25 params (and tokenizer data) at build time instead of on every cold start.
RUN python -c "from pinecone_text.sparse import BM25Encoder; BM25Encoder.default().encode_queries('warm up')"
COPY . .
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}"]
