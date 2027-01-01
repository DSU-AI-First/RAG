from datetime import datetime, timezone
from textwrap import wrap

import pymupdf

from celery_app import celery_app
from database.mongodb import get_collection
from utilities.chunker import chunker
from utilities.chunking_visualizer import generate_chunks
from utilities.document_safety import assess_document_safety
from utilities.embed_upsert import embed_and_upsert
from utilities.extractor import simple_extractor


def academic_chunks(document: dict) -> list[dict]:
    chunks = []
    strategy = document.get("chunking_strategy", "page")
    if strategy not in ("page", "paragraph", "paragraph_overlap"):
        raise ValueError(f"Unknown academic chunking strategy: {strategy}")
    with pymupdf.open(stream=bytes(document["pdf"]), filetype="pdf") as pdf:
        for page_number, page in enumerate(pdf, start=1):
            if strategy == "page":
                texts = wrap(page.get_text(), width=4000)
            else:
                page_text = "\n\n".join(
                    block[4].strip()
                    for block in page.get_text("blocks", sort=True)
                    if block[6] == 0 and block[4].strip()
                )
                overlap = 400 if strategy == "paragraph_overlap" else 0
                ranges = generate_chunks(page_text, "paragraph", 4000 - overlap, 0)
                texts = []
                for chunk in ranges:
                    start, end = chunk["start"], chunk["end"]
                    if not isinstance(start, int) or not isinstance(end, int):
                        raise ValueError("Invalid paragraph chunk offsets")
                    texts.append(page_text[max(0, start - overlap):end].strip())
            for text in texts:
                chunks.append({
                    "chunk_id": f"{document['_id']}_chunk_{len(chunks)}",
                    "doc_id": document["_id"],
                    "source": document["filename"],
                    "page": page_number,
                    "course_id": document["course_id"],
                    "topic_id": document["topic_id"],
                    "text": text,
                    "embed_text": text,
                })
    if not chunks:
        raise ValueError("PDF contains no selectable text")
    return chunks


MAX_RETRIES = 3


def ingest_document(document_id: str, domain: str = "sci_2025") -> None:
    """Run one ingestion attempt for a stored PDF. Shared by the Celery worker and Cloud Tasks."""
    if domain not in ("sci_2025", "dsu_lms"):
        raise ValueError(f"Unknown ingestion domain: {domain}")
    academic = domain == "dsu_lms"
    jobs = get_collection("academic_ingestion_jobs" if academic else "ingestion_jobs")
    job = jobs.find_one({"_id": document_id})
    if job is None:
        raise ValueError(f"Ingestion job not found: {document_id}")
    if job.get("status") == "DISCARDED":
        get_collection("academic_documents" if academic else "judgements").delete_one(
            {"_id": document_id}
        )
        return
    if job.get("status") in {"COMPLETED", "QUARANTINED"}:
        return

    pdfs = get_collection("academic_documents" if academic else "judgements")
    document = pdfs.find_one({"_id": document_id})
    if document is None:
        raise ValueError(f"PDF document not found: {document_id}")

    def set_status(status: str, **fields):
        jobs.update_one(
            {"_id": document_id},
            {"$set": {"status": status, "updated_at": datetime.now(timezone.utc), **fields}},
        )

    set_status("EXTRACTING_TEXT")
    if academic:
        chunks = academic_chunks(document)
    else:
        markdown = simple_extractor(bytes(document["pdf"]))
    if not academic and job["safety_check"]:
        safety_assessment = assess_document_safety(markdown)
        set_status("EXTRACTING_TEXT", safety_assessment=safety_assessment)

        flag = safety_assessment.get("flag")
        if flag == "unsafe":
            set_status("DISCARDED", safety_assessment=safety_assessment)
            pdfs.delete_one({"_id": document_id})
            return
        if flag == "check_for_review":
            set_status("QUARANTINED", safety_assessment=safety_assessment)
            return
        if flag != "safe":
            raise ValueError("Document safety screening returned an unknown flag")

    set_status("CHUNKING")
    if not academic:
        chunks = chunker(markdown, document["filename"])
        for index, chunk in enumerate(chunks):
            chunk["chunk_id"] = f"{document_id}_chunk_{index}"
            chunk["roles"] = document["roles"]
    set_status("CHUNKING", chunk_count=len(chunks))

    set_status("EMBEDDING_AND_UPSERTING")
    if academic:
        embed_and_upsert(chunks, namespace="dsu_lms")
    else:
        embed_and_upsert(chunks)
    set_status("COMPLETED", chunk_count=len(chunks), error=None)


def record_failed_attempt(document_id: str, domain: str, attempts: int, error: Exception, final: bool) -> None:
    """Store the attempt count, and mark the job FAILED once no retries are left."""
    try:
        jobs = get_collection("academic_ingestion_jobs" if domain == "dsu_lms" else "ingestion_jobs")
    except Exception:
        return  # database unreachable: nothing to record
    fields = {"attempt_count": attempts}
    if final:
        fields.update(status="FAILED", error=str(error), updated_at=datetime.now(timezone.utc))
    jobs.update_one({"_id": document_id}, {"$set": fields})


@celery_app.task(bind=True, name="tasks.process_pdf_ingestion", max_retries=MAX_RETRIES)
def process_pdf_ingestion(self, document_id: str, domain: str = "sci_2025"):
    """Celery entry point (local runs): one attempt, retried by Celery on failure."""
    try:
        ingest_document(document_id, domain)
    except Exception as error:
        final = self.request.retries >= self.max_retries
        record_failed_attempt(document_id, domain, self.request.retries + 1, error, final)
        if not final:
            raise self.retry(exc=error, countdown=10)
        raise
