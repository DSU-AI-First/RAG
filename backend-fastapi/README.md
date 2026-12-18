# RAG

Ingestion extracts selectable PDF text with PyMuPDF, stores chunk vectors in
Pinecone, and saves the original PDF with metadata in MongoDB's `judgements`
collection. Set `NVIDIA_API_KEY` and `MONGODB_URI` in the project `.env`. Set
`FRONTEND_ORIGINS` to comma-separated frontend origins without trailing slashes
(for example, `https://your-app.vercel.app`).
PDF uploads are limited to 15 MB to fit MongoDB's BSON document size limit.

Ingestion and the `/chunking` visualizer extract selectable text from PDFs.
Scanned PDFs without selectable text are not supported. The visualizer
generates chunks in memory, returns source offsets for highlighting, and does
not use the ingestion, embedding, or vector database pipeline.

The `/embedding-simulate` endpoint embeds three sentences using the same NVIDIA
embedding model and query configuration as retrieval. It returns full vectors
and cosine similarities without querying or writing to Pinecone.

The `/pipeline-explorer/run` endpoint runs the production query, embedding,
retrieval, optional reranking, context assembly, generation, and citation
validation stages without saving chat history. Its response includes each
stage's inputs, outputs, status, and any execution errors.

During legal PDF upload, optionally enable Nemotron screening for prompt-injection
attempts. If enabled, safe documents continue through ingestion, unsafe
documents are discarded and deleted, and documents needing review are
quarantined. If disabled, documents proceed directly from extraction to
chunking. Read the setting, assessment, and status from
`/ingest/status/{document_id}`. Optionally set `NEMOTRON_DOCUMENT_SAFETY_MODEL`
to choose the screening model.

Queries are screened before embedding, and generated answers are screened
before they are returned or saved, using separate Nemotron Safety Guard checks.
Neutral discussion of crimes or violence in legal judgments is allowed. Both
checks use `NVIDIA_API_KEY`; optionally set `NEMOTRON_QUERY_SAFETY_MODEL` or
`NEMOTRON_RESPONSE_SAFETY_MODEL` to configure their models independently. If
safety screening is unavailable or returns an invalid result, the request fails.

Uploads can be tagged for multiple roles in MongoDB and Pinecone. Chat retrieval
filters by the selected role; `default` searches across all roles.

PDF ingestion runs in a Celery worker. Set `RABBITMQ_URL` for the API and
worker, then start the worker from this directory with
`celery -A celery_app:celery_app worker --loglevel=info`.

For LMS PDFs, set a strong `LMS_INGEST_API_KEY` in the project `.env` and send
it in the `X-API-Key` header to `POST /academic/ingest`. Supply multipart form
fields `file`, `course_id`, and `topic_id`, and optionally `chunking_strategy`:
`paragraph` (default), `paragraph_overlap`, or `page`. Paragraph strategies
group extracted PDF text blocks within each page into chunks up to 4,000
characters; overlap repeats up to 400 characters from the preceding text on
the same page. Page-based chunks also stay within a page. Paragraph boundaries
are approximate because PDF text blocks do not always match paragraphs. Poll
`GET /academic/ingest/status/{document_id}` with the same header. Academic
PDFs and jobs are stored in the `academic_documents` and
`academic_ingestion_jobs` MongoDB collections; their vectors use the `dsu_lms`
Pinecone namespace in the existing index. Chunks preserve the filename, PDF
page, course and topic IDs. Only PDFs with selectable text are supported.
Existing legal documents, jobs and vectors remain in their current locations.
Academic uploads do not currently run document safety screening. Restart the
API and Celery worker after deploying this change.

LENA can retrieve academic chunks with `POST /retrieve`, using the same
`X-API-Key`. Send JSON such as:

```json
{"query": "What is a stack?", "course_id": "CSE101", "topic_id": "stacks", "top_k": 5}
```

Both IDs are required and matched exactly; `top_k` defaults to 5 and is limited
to 1-20. The response is `{"chunks": [...]}`, with each ranked chunk's ID,
document ID, text, filename (`source`), PDF page, course/topic IDs and score.
An empty result returns an empty list. Retrieval uses the `dsu_lms` namespace
and does not generate an answer. LENA must authorize the user for the requested
course before calling the service.

See [AI_SECURITY_README.md](AI_SECURITY_README.md) for the runtime guardrails
and their limitations.