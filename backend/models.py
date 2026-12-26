"""SQLAlchemy 2.0 ORM models shared across PostgreSQL and SQLite."""

from __future__ import annotations

from sqlalchemy import (
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Shipment(Base):
    __tablename__ = "shipments"

    tenant_key_hash: Mapped[str] = mapped_column(String(64), primary_key=True, server_default=text("'default'"))
    awb: Mapped[str] = mapped_column(String(128), primary_key=True)
    brand: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    payment_mode: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cod_amount: Mapped[int | None] = mapped_column(Integer, nullable=True)
    address_line1: Mapped[str | None] = mapped_column(Text, nullable=True)
    address_landmark: Mapped[str | None] = mapped_column(Text, nullable=True)
    address_city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    address_pincode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    customer_name: Mapped[str | None] = mapped_column(String(256), nullable=True)
    customer_phone: Mapped[str | None] = mapped_column(String(64), nullable=True)
    preferred_language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    opted_out: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    next_attempt_date: Mapped[str | None] = mapped_column(String(32), nullable=True)
    next_attempt_slot: Mapped[str | None] = mapped_column(String(32), nullable=True)
    raw: Mapped[str] = mapped_column(Text, nullable=False)
    first_seen_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)

    ndr_events: Mapped[list["NdrEvent"]] = relationship(back_populates="shipment", cascade="all, delete-orphan")
    conversations: Mapped[list["Conversation"]] = relationship(back_populates="shipment", cascade="all, delete-orphan")


class NdrEvent(Base):
    __tablename__ = "ndr_events"

    tenant_key_hash: Mapped[str] = mapped_column(String(64), primary_key=True, server_default=text("'default'"))
    ndr_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    awb: Mapped[str] = mapped_column(String(128), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(64), nullable=False)
    courier_remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    attempt_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempted_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    raw: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)

    shipment: Mapped["Shipment"] = relationship(back_populates="ndr_events")

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_key_hash", "awb"],
            ["shipments.tenant_key_hash", "shipments.awb"],
            name="fk_ndr_shipment_tenant",
            ondelete="CASCADE",
        ),
        Index("idx_ndr_awb", "awb"),
        Index("idx_ndr_tenant_awb", "tenant_key_hash", "awb"),
        Index("idx_ndr_attempted", "attempted_at"),
    )


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    tenant_key_hash: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'default'"))
    awb: Mapped[str] = mapped_column(String(128), nullable=False)
    ndr_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    brand: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    language: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'en'"))
    status: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'new'"))
    outcome_action: Mapped[str | None] = mapped_column(String(64), nullable=True)
    outcome_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    pending_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    tms_key: Mapped[str | None] = mapped_column(String(256), nullable=True)
    tms_key_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'api'"))
    started_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_message_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_customer_message_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolved_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reminder_sent_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reminder_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    takeover_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    takeover_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    llm_calls: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    llm_prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    llm_completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    llm_cost_paise: Mapped[float] = mapped_column(Float, nullable=False, server_default=text("0"))
    messages_sent: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)

    shipment: Mapped["Shipment"] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(back_populates="conversation", cascade="all, delete-orphan")

    __table_args__ = (
        ForeignKeyConstraint(
            ["tenant_key_hash", "awb"],
            ["shipments.tenant_key_hash", "shipments.awb"],
            name="fk_conv_shipment_tenant",
            ondelete="CASCADE",
        ),
        Index("idx_conv_status", "status"),
        Index("idx_conv_awb", "awb"),
        Index("idx_conv_started", "started_at"),
        Index("idx_conv_keyhash", "tms_key_hash"),
        Index(
            "idx_conv_open_unique",
            "awb",
            "tms_key_hash",
            "source",
            unique=True,
            postgresql_where=text("status IN ('new','outreach','awaiting','needs_input','pending_confirm')"),
            sqlite_where=text("status IN ('new','outreach','awaiting','needs_input','pending_confirm')"),
        ),
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String(128), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    sender: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    masked_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")

    __table_args__ = (Index("idx_msg_conv", "conversation_id", "created_at"),)


class WriteLedger(Base):
    __tablename__ = "writes"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    conversation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    tenant_key_hash: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'default'"))
    awb: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(256), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    response: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        Index("idx_writes_awb", "awb"),
        Index("idx_writes_tenant_awb", "tenant_key_hash", "awb"),
        Index("idx_writes_status", "status"),
    )


class TimelineEvent(Base):
    __tablename__ = "timeline"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_key_hash: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'default'"))
    awb: Mapped[str] = mapped_column(String(128), nullable=False)
    conversation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    event: Mapped[str] = mapped_column(String(128), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'agent'"))
    at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        Index("idx_tl_awb", "awb", "at"),
        Index("idx_tl_tenant_awb", "tenant_key_hash", "awb", "at"),
    )


class BrandConfig(Base):
    __tablename__ = "brand_config"

    brand: Mapped[str] = mapped_column(String(128), primary_key=True)
    tone: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'warm'"))
    allowed_actions: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("""'["reattempt","address_update","prepaid","rto","opt_out"]'""")
    )
    languages: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("""'["en","hi","ta","hinglish"]'""")
    )
    signature: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[str] = mapped_column(String(64), nullable=False)


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    mode: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'running'"))
    started_at: Mapped[str] = mapped_column(String(64), nullable=False)
    finished_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    total: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    correct: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    rescued: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    cost_paise: Mapped[float] = mapped_column(Float, nullable=False, server_default=text("0"))
    report: Mapped[str | None] = mapped_column(Text, nullable=True)

    results: Mapped[list["EvalResult"]] = relationship(back_populates="run", cascade="all, delete-orphan")


class EvalResult(Base):
    __tablename__ = "eval_results"

    run_id: Mapped[str] = mapped_column(String(128), ForeignKey("eval_runs.id", ondelete="CASCADE"), primary_key=True)
    conversation_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    gold_action: Mapped[str] = mapped_column(String(64), nullable=False)
    predicted_action: Mapped[str | None] = mapped_column(String(64), nullable=True)
    correct: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    run: Mapped["EvalRun"] = relationship(back_populates="results")


class WebhookEvent(Base):
    __tablename__ = "webhook_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False)

    __table_args__ = (
        Index(
            "idx_webhook_hash",
            "event_hash",
            unique=True,
            postgresql_where=text("event_hash IS NOT NULL"),
            sqlite_where=text("event_hash IS NOT NULL"),
        ),
    )


class SchemaMigration(Base):
    __tablename__ = "schema_migrations"

    version: Mapped[str] = mapped_column(String(128), primary_key=True)
    applied_at: Mapped[str] = mapped_column(String(64), nullable=False)


class DbLock(Base):
    __tablename__ = "db_locks"

    name: Mapped[str] = mapped_column(String(256), primary_key=True)
    owner: Mapped[str] = mapped_column(String(128), nullable=False)
    expires_at: Mapped[str] = mapped_column(String(64), nullable=False)


class PiiAudit(Base):
    __tablename__ = "pii_audit"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    actor: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str | None] = mapped_column(String(128), nullable=True)
    at: Mapped[str] = mapped_column(String(64), nullable=False)


class MetaEntry(Base):
    __tablename__ = "meta"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
