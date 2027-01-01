import os
import re
import unittest
from unittest.mock import MagicMock, patch

import pymupdf
from fastapi.testclient import TestClient

import tasks
from main import app
from utilities.embed_upsert import upsert


def sample_pdf() -> bytes:
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "First page")
        pdf.new_page().insert_text((72, 72), "Second page")
        return pdf.tobytes()


def paragraphs_pdf() -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page(width=800, height=1000)
        for i in range(65):
            page.insert_text(
                (30, 20 + i * 14),
                f"Paragraph {i:03d} " + "alpha beta gamma delta " * 5,
                fontsize=6,
            )
        return pdf.tobytes()


class AcademicIngestionTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.env = patch.dict(os.environ, {"LMS_INGEST_API_KEY": "test-key"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_api_authentication_and_validation(self):
        with patch("routers.ingest_api.get_collection") as collection:
            response = self.client.post("/academic/ingest")
            self.assertEqual(response.status_code, 401)
            response = self.client.get(
                "/academic/ingest/status/some-id", headers={"X-API-Key": "wrong"}
            )
            self.assertEqual(response.status_code, 401)
            response = self.client.post(
                "/academic/ingest",
                headers={"X-API-Key": "test-key"},
                files={"file": ("notes.pdf", b"not a pdf", "application/pdf")},
                data={"course_id": "CSE101", "topic_id": "trees"},
            )
            self.assertEqual(response.status_code, 400)
            with patch.dict(os.environ, {"LMS_INGEST_API_KEY": ""}):
                response = self.client.get(
                    "/academic/ingest/status/some-id", headers={"X-API-Key": "test-key"}
                )
                self.assertEqual(response.status_code, 503)
            collection.assert_not_called()

    def test_upload_stores_academic_document_and_queues_academic_job(self):
        documents, jobs = MagicMock(), MagicMock()
        collections = {"academic_documents": documents, "academic_ingestion_jobs": jobs}
        with patch("routers.ingest_api.get_collection", side_effect=collections.get), patch(
            "routers.ingest_api.enqueue_ingestion"
        ) as enqueue:
            response = self.client.post(
                "/academic/ingest",
                headers={"X-API-Key": "test-key"},
                files={"file": ("notes.pdf", sample_pdf(), "application/pdf")},
                data={"course_id": "CSE101", "topic_id": "trees"},
            )
        self.assertEqual(response.status_code, 202)
        document = documents.insert_one.call_args.args[0]
        self.assertEqual(document["course_id"], "CSE101")
        self.assertEqual(document["topic_id"], "trees")
        self.assertEqual(document["chunking_strategy"], "paragraph")
        self.assertEqual(response.json()["chunking_strategy"], "paragraph")
        self.assertEqual(document["_id"], response.json()["document_id"])
        self.assertEqual(enqueue.call_args.args[0], document["_id"])
        self.assertEqual(enqueue.call_args.kwargs["domain"], "dsu_lms")
        jobs.insert_one.assert_called_once()

    def test_selected_strategy_is_saved_and_invalid_strategy_is_rejected(self):
        documents, jobs = MagicMock(), MagicMock()
        collections = {"academic_documents": documents, "academic_ingestion_jobs": jobs}
        with patch("routers.ingest_api.get_collection", side_effect=collections.get), patch(
            "routers.ingest_api.enqueue_ingestion"
        ):
            for strategy in ("paragraph_overlap", "page", "invalid"):
                with self.subTest(strategy=strategy):
                    response = self.client.post(
                        "/academic/ingest",
                        headers={"X-API-Key": "test-key"},
                        files={"file": ("notes.pdf", sample_pdf(), "application/pdf")},
                        data={"course_id": "CSE101", "topic_id": "trees",
                              "chunking_strategy": strategy},
                    )
                    if strategy == "invalid":
                        self.assertEqual(response.status_code, 422)
                    else:
                        self.assertEqual(response.status_code, 202)
                        self.assertEqual(
                            documents.insert_one.call_args.args[0]["chunking_strategy"], strategy
                        )
                        self.assertEqual(jobs.insert_one.call_args.args[0]["chunking_strategy"], strategy)
        self.assertEqual(documents.insert_one.call_count, 2)
        self.assertEqual(jobs.insert_one.call_count, 2)

    def test_paragraph_strategies_group_pdf_blocks_and_overlap(self):
        document = {
            "_id": "document-1", "pdf": paragraphs_pdf(), "filename": "notes.pdf",
            "course_id": "CSE101", "topic_id": "trees",
        }
        plain = tasks.academic_chunks({**document, "chunking_strategy": "paragraph"})
        overlapping = tasks.academic_chunks({**document, "chunking_strategy": "paragraph_overlap"})
        page = tasks.academic_chunks({**document, "chunking_strategy": "page"})
        self.assertGreater(len(plain), 1)
        self.assertGreater(len(overlapping), 1)
        self.assertTrue(all(len(chunk["text"]) <= 4000 for chunk in plain + overlapping + page))
        last_plain_paragraph = re.findall(r"Paragraph \d+", plain[0]["text"])[-1]
        self.assertNotIn(last_plain_paragraph, plain[1]["text"])
        last_overlap_paragraph = re.findall(r"Paragraph \d+", overlapping[0]["text"])[-1]
        self.assertIn(last_overlap_paragraph, overlapping[1]["text"])
        self.assertEqual(tasks.academic_chunks(document), page)
        self.assertNotEqual(plain, page)
        self.assertTrue(all(chunk["page"] == 1 for chunk in plain + overlapping + page))

    def test_academic_worker_uses_separate_collections_and_page_metadata(self):
        documents, jobs = MagicMock(), MagicMock()
        jobs.find_one.return_value = {"status": "QUEUED"}
        documents.find_one.return_value = {
            "_id": "document-1",
            "pdf": sample_pdf(),
            "filename": "notes.pdf",
            "course_id": "CSE101",
            "topic_id": "trees",
            "chunking_strategy": "paragraph_overlap",
        }
        collections = {"academic_documents": documents, "academic_ingestion_jobs": jobs}
        with patch("tasks.get_collection", side_effect=collections.get), patch(
            "tasks.embed_and_upsert"
        ) as embed:
            tasks.process_pdf_ingestion.run("document-1", "dsu_lms")
        chunks = embed.call_args.args[0]
        self.assertEqual(embed.call_args.kwargs["namespace"], "dsu_lms")
        self.assertEqual([chunk["page"] for chunk in chunks], [1, 2])
        self.assertEqual([chunk["text"] for chunk in chunks], ["First page", "Second page"])
        self.assertTrue(all(chunk["course_id"] == "CSE101" for chunk in chunks))
        self.assertTrue(all(chunk["topic_id"] == "trees" for chunk in chunks))
        self.assertTrue(all(chunk["source"] == "notes.pdf" for chunk in chunks))

    def test_queue_failure_is_reported_in_academic_job(self):
        documents, jobs = MagicMock(), MagicMock()
        collections = {"academic_documents": documents, "academic_ingestion_jobs": jobs}
        with patch("routers.ingest_api.get_collection", side_effect=collections.get), patch(
            "routers.ingest_api.enqueue_ingestion", side_effect=ConnectionError("broker unavailable")
        ):
            response = self.client.post(
                "/academic/ingest",
                headers={"X-API-Key": "test-key"},
                files={"file": ("notes.pdf", sample_pdf(), "application/pdf")},
                data={"course_id": "CSE101", "topic_id": "trees"},
            )
        self.assertEqual(response.status_code, 503)
        self.assertEqual(jobs.update_one.call_args.args[1]["$set"]["status"], "FAILED")

    def test_legal_worker_keeps_existing_storage_and_namespace(self):
        documents, jobs = MagicMock(), MagicMock()
        jobs.find_one.return_value = {"status": "QUEUED", "safety_check": False}
        documents.find_one.return_value = {
            "_id": "legal-1", "pdf": b"%PDF-legal", "filename": "legal.pdf", "roles": ["student"]
        }
        collections = {"judgements": documents, "ingestion_jobs": jobs}
        with patch("tasks.get_collection", side_effect=collections.get), patch(
            "tasks.simple_extractor", return_value="legal text"
        ), patch("tasks.chunker", return_value=[{"text": "legal text"}]), patch(
            "tasks.embed_and_upsert"
        ) as embed:
            tasks.process_pdf_ingestion.run("legal-1")
        self.assertEqual(embed.call_args.args[0][0]["roles"], ["student"])
        self.assertEqual(embed.call_args.kwargs, {})

    def test_upsert_routes_domains_without_changing_legal_default(self):
        index = MagicMock()
        with patch.dict(os.environ, {"PINECONE_API_KEY": "test", "TESTING": "false"}), patch(
            "utilities.embed_upsert.Pinecone"
        ) as pinecone:
            pinecone.return_value.Index.return_value = index
            chunks = [{"chunk_id": "id", "text": "text", "embed_text": "text"}]
            upsert(chunks, [{}], [[0.1]])
            upsert(chunks, [{}], [[0.1]], namespace="dsu_lms")
        self.assertEqual(index.upsert.call_args_list[0].kwargs["namespace"], "")
        self.assertEqual(index.upsert.call_args_list[1].kwargs["namespace"], "dsu_lms")

    def test_testing_namespace_keeps_academic_and_legal_vectors_separate(self):
        index = MagicMock()
        with patch.dict(os.environ, {"PINECONE_API_KEY": "test", "TESTING": "true"}), patch(
            "utilities.embed_upsert.Pinecone"
        ) as pinecone:
            pinecone.return_value.Index.return_value = index
            chunks = [{"chunk_id": "id", "text": "text", "embed_text": "text"}]
            upsert(chunks, [{}], [[0.1]])
            upsert(chunks, [{}], [[0.1]], namespace="dsu_lms")
        self.assertEqual(index.upsert.call_args_list[0].kwargs["namespace"], "rag-security-testing")
        self.assertEqual(
            index.upsert.call_args_list[1].kwargs["namespace"], "rag-security-testing-dsu_lms"
        )

    def test_empty_pdf_fails_instead_of_succeeding_without_chunks(self):
        with pymupdf.open() as pdf:
            pdf.new_page()
            content = pdf.tobytes()
        with self.assertRaisesRegex(ValueError, "no selectable text"):
            tasks.academic_chunks({"pdf": content})


if __name__ == "__main__":
    unittest.main()
