from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from .chunking import Strategy


class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=12, max_length=128)


class BaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100, pattern=r"\S")


class ChunkOptions(BaseModel):
    chunk_size: int = Field(400, ge=32, le=500)
    chunk_overlap: int = Field(60, ge=0, le=499)
    chunk_strategy: Strategy = "recursive"

    @model_validator(mode="after")
    def validate_overlap(self):
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("Overlap must be less than chunk size")
        return self


class RetrievalRequest(BaseModel):
    kb_id: UUID
    question: str = Field(min_length=1, max_length=1200, pattern=r"\S")
    document_id: UUID | None = None
    file_type: str | None = Field(None, max_length=12)
    version: int | None = Field(None, ge=1)
    top_k: int = Field(5, ge=1, le=15)
    strategy: Literal["semantic", "keyword", "hybrid"] = "hybrid"
    rerank: bool = False


class Query(RetrievalRequest):
    conversation_id: UUID | None = None
    temperature: float = Field(0.1, ge=0, le=1)
    model: str | None = Field(None, max_length=128)


class Citation(BaseModel):
    chunk_id: UUID
    document_id: UUID
    filename: str
    page: int | None
    heading: str | None
    version: int
    excerpt: str


class Answer(BaseModel):
    answer: str
    citations: list[Citation]
    unsupported: bool
    conversation_id: UUID
    message_id: UUID


class Feedback(BaseModel):
    message_id: UUID
    rating: Literal[-1, 1]
