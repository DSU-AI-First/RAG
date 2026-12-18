import os

from fastapi import APIRouter, Depends, HTTPException
from pinecone import Pinecone
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from routers.ingest_api import require_lms_api_key
from utilities.embed_upsert import INDEX_NAME, embed_query, pinecone_namespace

router = APIRouter(tags=["retrieval"])


class RetrievalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=4000)
    course_id: str = Field(min_length=1, max_length=200)
    topic_id: str = Field(min_length=1, max_length=200)
    top_k: int = Field(default=5, ge=1, le=20)

    @field_validator("query", "course_id", "topic_id")
    @classmethod
    def strip_and_validate(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Must not be blank")
        return value


class RetrievedChunk(BaseModel):
    chunk_id: str
    doc_id: str
    text: str
    source: str
    page: int
    course_id: str
    topic_id: str
    score: float


class RetrievalResponse(BaseModel):
    chunks: list[RetrievedChunk]


@router.post("/retrieve", response_model=RetrievalResponse, dependencies=[Depends(require_lms_api_key)])
def retrieve(request: RetrievalRequest) -> RetrievalResponse:
    sparse_vector, dense_vector = embed_query(request.query)
    index = Pinecone(api_key=os.environ["PINECONE_API_KEY"]).Index(INDEX_NAME)
    matches = index.query(
        vector=dense_vector,
        sparse_vector=sparse_vector,
        top_k=request.top_k,
        include_metadata=True,
        namespace=pinecone_namespace("dsu_lms"),
        filter={
            "course_id": {"$eq": request.course_id},
            "topic_id": {"$eq": request.topic_id},
        },
    ).matches

    chunks = []
    for match in matches:
        metadata = match.metadata or {}
        if metadata.get("course_id") != request.course_id or metadata.get("topic_id") != request.topic_id:
            raise HTTPException(status_code=502, detail="Retrieved chunk does not match the requested course and topic")
        try:
            chunks.append(RetrievedChunk.model_validate({
                "chunk_id": match.id,
                "doc_id": metadata.get("doc_id"),
                "text": metadata.get("text"),
                "source": metadata.get("source"),
                "page": metadata.get("page"),
                "course_id": metadata.get("course_id"),
                "topic_id": metadata.get("topic_id"),
                "score": match.score,
            }))
        except ValidationError as error:
            raise HTTPException(status_code=502, detail="Retrieved chunk has invalid metadata") from error
    return RetrievalResponse(chunks=chunks)
