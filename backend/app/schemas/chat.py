import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ChatSource(BaseModel):
    """Retrieved KTU academic source chunk."""

    title: str = Field(..., description="Subject code or title of the source")
    module: Optional[str] = Field(None, description="Module number or name")
    topic: Optional[str] = Field(None, description="Chapter or topic title")
    page: Optional[int] = Field(None, description="Page number if available")
    slide: Optional[int] = Field(None, description="Slide number if available")
    source_type: Optional[str] = Field(None, description="Document source format ('pdf' or 'pptx')")
    score: Optional[float] = Field(None, description="Retrieval fusion score")


class ChatRequest(BaseModel):
    """Student chat message request payload."""

    message: str = Field(..., min_length=1, description="Student academic query or prompt")
    session_id: Optional[str] = Field(None, description="UUID of existing session, or null for new chat")
    subject_code: Optional[str] = Field(
        None,
        description="Optional KTU subject code to scope retrieval (e.g. 'CST201')",
    )
    stream: bool = Field(default=False, description="Flag requesting Server-Sent Events (SSE) token streaming")


class ChatResponse(BaseModel):
    """Direct non-streaming chat answer payload."""

    session_id: str = Field(..., description="Active chat session UUID")
    message: str = Field(..., description="Original user message")
    answer: str = Field(..., description="Generated academic assistant explanation")
    sources: List[ChatSource] = Field(default_factory=list, description="Grounding KTU academic references")
    role: str = Field(default="assistant", description="Message author role")


class ChatMessageResponse(BaseModel):
    """Stored chat message entity."""

    id: uuid.UUID
    session_id: uuid.UUID
    role: str
    content: str
    created_at: datetime


class ChatSessionResponse(BaseModel):
    """Chat session header summary."""

    id: uuid.UUID
    user_id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ChatSessionDetailResponse(BaseModel):
    """Full session detail with ordered conversation history."""

    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime
    messages: List[ChatMessageResponse] = Field(default_factory=list)


class ChatSessionListResponse(BaseModel):
    """List of student chat sessions."""

    sessions: List[ChatSessionResponse] = Field(default_factory=list)
    total: int
