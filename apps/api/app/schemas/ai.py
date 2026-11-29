from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

LanguageLiteral = Literal["en", "sw"]
KnowledgeDocType = Literal[
    "faq",
    "package_info",
    "support_contact",
    "operating_hours",
    "installation",
    "service_area",
    "payment_instructions",
    "other",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ChatRequest(_Strict):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: UUID | None = None
    # The user's Infinity Billing EN/SW setting (a preference, not authority).
    language: LanguageLiteral | None = None
    stream: bool = False


class MessageRequest(_Strict):
    message: str = Field(min_length=1, max_length=4000)
    language: LanguageLiteral | None = None
    stream: bool = False


class ConversationCreate(_Strict):
    title: str | None = Field(default=None, max_length=80)
    language: LanguageLiteral = "en"


class ConversationRead(BaseModel):
    id: UUID
    title: str
    language: str
    created_at: datetime
    updated_at: datetime


class MessageRead(BaseModel):
    id: UUID
    role: str
    content: str
    sources: list[str]
    language: str | None
    created_at: datetime


class ConversationDetail(ConversationRead):
    messages: list[MessageRead]


class ChatResult(BaseModel):
    conversation_id: UUID | None
    language: str | None
    answer: str
    sources: list[str]
    proposals: list[dict[str, Any]]
    escalate: bool
    blocked: str | None = None
    error: dict[str, str] | None = None


class ActionDecision(_Strict):
    approve: bool


class ActionDecisionResult(BaseModel):
    proposal_id: UUID
    status: str


class AIStatusRead(BaseModel):
    enabled: bool
    reason: str | None
    scope: str
    customer_assistant_enabled: bool
    daily_limit: int
    used_today: int


class KnowledgeEntryWrite(_Strict):
    doc_type: KnowledgeDocType
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=4000)
    customer_visible: bool = True
    source_ref: str | None = Field(default=None, max_length=200)


class KnowledgeEntryRead(BaseModel):
    id: UUID
    doc_type: str
    title: str
    body: str
    customer_visible: bool
    source_ref: str | None
    updated_at: datetime


class TenantAISettingsWrite(_Strict):
    enabled: bool
    daily_message_limit: int | None = Field(default=None, ge=0, le=100_000)


class TenantAISettingsRead(BaseModel):
    tenant_id: UUID
    enabled: bool
    daily_message_limit: int | None
    used_today: int


class CustomerChatTurn(_Strict):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=1000)


class CustomerChatRequest(_Strict):
    message: str = Field(min_length=1, max_length=1000)
    history: list[CustomerChatTurn] = Field(default_factory=list, max_length=6)
    language: LanguageLiteral | None = None


class CustomerChatResult(BaseModel):
    answer: str
    language: str
    sources: list[str]
    escalate: bool
