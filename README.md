# RAG
## Cloud Run

`backend-fastapi/Dockerfile` builds the API. On Cloud Run set `EMBEDDING_PROVIDER=gemini`
(Gemini embeddings on Vertex AI, index `rag-hybrid-gemini`), `CLOUD_TASKS_QUEUE` and
`SERVICE_URL` (ingestion runs through Cloud Tasks instead of Celery), plus
`GOOGLE_GENAI_USE_VERTEXAI=true`, `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION`.
Without these the app runs as before: NVIDIA embeddings and Celery + RabbitMQ.
