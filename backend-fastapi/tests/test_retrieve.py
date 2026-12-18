import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        env = patch.dict(os.environ, {
            "LMS_INGEST_API_KEY": "test-key",
            "PINECONE_API_KEY": "test-pinecone-key",
            "TESTING": "false",
        })
        env.start()
        self.addCleanup(env.stop)
        self.body = {"query": " stacks ", "course_id": " CSE101 ", "topic_id": " trees "}

    def test_scoped_retrieval_returns_ranked_chunks(self):
        metadata = {
            "doc_id": "document-1", "text": "A stack is LIFO.", "source": "notes.pdf",
            "page": 2.0, "course_id": "CSE101", "topic_id": "trees",
        }
        matches = [
            SimpleNamespace(id="chunk-1", score=0.9, metadata=metadata),
            SimpleNamespace(id="chunk-2", score=0.7, metadata={**metadata, "page": 3.0}),
        ]
        with patch("routers.retrieve.embed_query", return_value=({"indices": [1], "values": [0.2]}, [0.1])) as embed, patch(
            "routers.retrieve.Pinecone"
        ) as pinecone:
            index = pinecone.return_value.Index.return_value
            index.query.return_value.matches = matches
            response = self.client.post(
                "/retrieve", headers={"X-API-Key": "test-key"}, json={**self.body, "top_k": 2}
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"chunks": [
            {"chunk_id": "chunk-1", "doc_id": "document-1", "text": "A stack is LIFO.",
             "source": "notes.pdf", "page": 2, "course_id": "CSE101", "topic_id": "trees", "score": 0.9},
            {"chunk_id": "chunk-2", "doc_id": "document-1", "text": "A stack is LIFO.",
             "source": "notes.pdf", "page": 3, "course_id": "CSE101", "topic_id": "trees", "score": 0.7},
        ]})
        embed.assert_called_once_with("stacks")
        self.assertEqual(index.query.call_args.kwargs, {
            "vector": [0.1], "sparse_vector": {"indices": [1], "values": [0.2]},
            "top_k": 2, "include_metadata": True, "namespace": "dsu_lms",
            "filter": {"course_id": {"$eq": "CSE101"}, "topic_id": {"$eq": "trees"}},
        })

    def test_empty_results_and_testing_namespace(self):
        with patch.dict(os.environ, {"TESTING": "true"}), patch(
            "routers.retrieve.embed_query", return_value=({}, [0.1])
        ), patch("routers.retrieve.Pinecone") as pinecone:
            index = pinecone.return_value.Index.return_value
            index.query.return_value.matches = []
            response = self.client.post("/retrieve", headers={"X-API-Key": "test-key"}, json=self.body)
        self.assertEqual(response.json(), {"chunks": []})
        self.assertEqual(index.query.call_args.kwargs["namespace"], "rag-security-testing-dsu_lms")
        self.assertEqual(index.query.call_args.kwargs["top_k"], 5)

    def test_authentication_and_invalid_requests_do_not_embed(self):
        with patch("routers.retrieve.embed_query") as embed:
            for headers in ({}, {"X-API-Key": "wrong"}):
                response = self.client.post("/retrieve", headers=headers, json=self.body)
                self.assertEqual(response.status_code, 401)
            for body in (
                {**self.body, "query": " "},
                {**self.body, "course_id": ""},
                {**self.body, "topic_id": " "},
                {**self.body, "top_k": 0},
                {**self.body, "top_k": 21},
                {**self.body, "namespace": "sci_2025"},
            ):
                response = self.client.post("/retrieve", headers={"X-API-Key": "test-key"}, json=body)
                self.assertEqual(response.status_code, 422)
            embed.assert_not_called()

    def test_invalid_or_cross_course_metadata_is_not_returned(self):
        metadata = {
            "doc_id": "document-1", "text": "text", "source": "notes.pdf",
            "page": 1, "course_id": "CSE101", "topic_id": "trees",
        }
        with patch("routers.retrieve.embed_query", return_value=({}, [0.1])), patch(
            "routers.retrieve.Pinecone"
        ) as pinecone:
            index = pinecone.return_value.Index.return_value
            for invalid in ({**metadata, "course_id": "OTHER"}, {**metadata, "topic_id": "OTHER"},
                            {**metadata, "page": None}):
                index.query.return_value.matches = [
                    SimpleNamespace(id="chunk-1", score=0.9, metadata=invalid)
                ]
                response = self.client.post("/retrieve", headers={"X-API-Key": "test-key"}, json=self.body)
                self.assertEqual(response.status_code, 502)


if __name__ == "__main__":
    unittest.main()
