"""Initial schema revision matching backend.models across PostgreSQL and SQLite.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-25 20:45:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "shipments",
        sa.Column("awb", sa.String(128), primary_key=True),
        sa.Column("brand", sa.String(128), nullable=False),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("payment_mode", sa.String(64), nullable=True),
        sa.Column("cod_amount", sa.Integer(), nullable=True),
        sa.Column("address_line1", sa.Text(), nullable=True),
        sa.Column("address_landmark", sa.Text(), nullable=True),
        sa.Column("address_city", sa.String(128), nullable=True),
        sa.Column("address_pincode", sa.String(16), nullable=True),
        sa.Column("customer_name", sa.String(256), nullable=True),
        sa.Column("customer_phone", sa.String(64), nullable=True),
        sa.Column("preferred_language", sa.String(32), nullable=True),
        sa.Column("opted_out", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("next_attempt_date", sa.String(32), nullable=True),
        sa.Column("next_attempt_slot", sa.String(32), nullable=True),
        sa.Column("raw", sa.Text(), nullable=False),
        sa.Column("first_seen_at", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.String(64), nullable=False),
    )

    op.create_table(
        "ndr_events",
        sa.Column("ndr_id", sa.String(128), primary_key=True),
        sa.Column("awb", sa.String(128), sa.ForeignKey("shipments.awb", ondelete="CASCADE"), nullable=False),
        sa.Column("reason_code", sa.String(64), nullable=False),
        sa.Column("courier_remark", sa.Text(), nullable=True),
        sa.Column("attempt_no", sa.Integer(), nullable=True),
        sa.Column("attempted_at", sa.String(64), nullable=True),
        sa.Column("raw", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("idx_ndr_awb", "ndr_events", ["awb"])
    op.create_index("idx_ndr_attempted", "ndr_events", ["attempted_at"])

    op.create_table(
        "conversations",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("awb", sa.String(128), sa.ForeignKey("shipments.awb", ondelete="CASCADE"), nullable=False),
        sa.Column("ndr_id", sa.String(128), nullable=True),
        sa.Column("brand", sa.String(128), nullable=True),
        sa.Column("reason_code", sa.String(64), nullable=True),
        sa.Column("language", sa.String(32), nullable=False, server_default=sa.text("'en'")),
        sa.Column("status", sa.String(64), nullable=False, server_default=sa.text("'new'")),
        sa.Column("outcome_action", sa.String(64), nullable=True),
        sa.Column("outcome_json", sa.Text(), nullable=True),
        sa.Column("pending_json", sa.Text(), nullable=True),
        sa.Column("tms_key", sa.String(256), nullable=True),
        sa.Column("tms_key_hash", sa.String(64), nullable=True),
        sa.Column("source", sa.String(32), nullable=False, server_default=sa.text("'api'")),
        sa.Column("started_at", sa.String(64), nullable=True),
        sa.Column("last_message_at", sa.String(64), nullable=True),
        sa.Column("last_customer_message_at", sa.String(64), nullable=True),
        sa.Column("resolved_at", sa.String(64), nullable=True),
        sa.Column("reminder_sent_at", sa.String(64), nullable=True),
        sa.Column("reminder_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("takeover_by", sa.String(128), nullable=True),
        sa.Column("takeover_at", sa.String(64), nullable=True),
        sa.Column("llm_calls", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("llm_prompt_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("llm_completion_tokens", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("llm_cost_paise", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("messages_sent", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.String(64), nullable=False),
    )
    op.create_index("idx_conv_status", "conversations", ["status"])
    op.create_index("idx_conv_awb", "conversations", ["awb"])
    op.create_index("idx_conv_started", "conversations", ["started_at"])
    op.create_index("idx_conv_keyhash", "conversations", ["tms_key_hash"])
    op.create_index(
        "idx_conv_open_unique",
        "conversations",
        ["awb", "tms_key_hash", "source"],
        unique=True,
        postgresql_where=sa.text("status IN ('new','outreach','awaiting','needs_input','pending_confirm')"),
        sqlite_where=sa.text("status IN ('new','outreach','awaiting','needs_input','pending_confirm')"),
    )

    op.create_table(
        "messages",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("conversation_id", sa.String(128), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sender", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("masked_text", sa.Text(), nullable=True),
        sa.Column("meta", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index("idx_msg_conv", "messages", ["conversation_id", "created_at"])

    op.create_table(
        "writes",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("conversation_id", sa.String(128), nullable=True),
        sa.Column("awb", sa.String(128), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("idempotency_key", sa.String(256), nullable=False, unique=True),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("response", sa.Text(), nullable=True),
        sa.Column("created_at", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.String(64), nullable=False),
    )
    op.create_index("idx_writes_awb", "writes", ["awb"])
    op.create_index("idx_writes_status", "writes", ["status"])

    op.create_table(
        "timeline",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("awb", sa.String(128), nullable=False),
        sa.Column("conversation_id", sa.String(128), nullable=True),
        sa.Column("event", sa.String(128), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("source", sa.String(64), nullable=False, server_default=sa.text("'agent'")),
        sa.Column("at", sa.String(64), nullable=False),
    )
    op.create_index("idx_tl_awb", "timeline", ["awb", "at"])

    op.create_table(
        "brand_config",
        sa.Column("brand", sa.String(128), primary_key=True),
        sa.Column("tone", sa.String(64), nullable=False, server_default=sa.text("'warm'")),
        sa.Column("allowed_actions", sa.Text(), nullable=False),
        sa.Column("languages", sa.Text(), nullable=False),
        sa.Column("signature", sa.Text(), nullable=True),
        sa.Column("updated_at", sa.String(64), nullable=False),
    )

    op.create_table(
        "eval_runs",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("mode", sa.String(64), nullable=False),
        sa.Column("status", sa.String(64), nullable=False, server_default=sa.text("'running'")),
        sa.Column("started_at", sa.String(64), nullable=False),
        sa.Column("finished_at", sa.String(64), nullable=True),
        sa.Column("total", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("correct", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("accuracy", sa.Float(), nullable=True),
        sa.Column("rescued", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("cost_paise", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("report", sa.Text(), nullable=True),
    )

    op.create_table(
        "eval_results",
        sa.Column("run_id", sa.String(128), sa.ForeignKey("eval_runs.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("conversation_id", sa.String(128), primary_key=True),
        sa.Column("reason_code", sa.String(64), nullable=True),
        sa.Column("language", sa.String(32), nullable=True),
        sa.Column("gold_action", sa.String(64), nullable=False),
        sa.Column("predicted_action", sa.String(64), nullable=True),
        sa.Column("correct", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("detail", sa.Text(), nullable=True),
    )

    op.create_table(
        "webhook_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("event_hash", sa.String(64), nullable=True),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("created_at", sa.String(64), nullable=False),
    )
    op.create_index(
        "idx_webhook_hash",
        "webhook_events",
        ["event_hash"],
        unique=True,
        postgresql_where=sa.text("event_hash IS NOT NULL"),
        sqlite_where=sa.text("event_hash IS NOT NULL"),
    )

    op.create_table(
        "schema_migrations",
        sa.Column("version", sa.String(128), primary_key=True),
        sa.Column("applied_at", sa.String(64), nullable=False),
    )

    op.create_table(
        "db_locks",
        sa.Column("name", sa.String(256), primary_key=True),
        sa.Column("owner", sa.String(128), nullable=False),
        sa.Column("expires_at", sa.String(64), nullable=False),
    )

    op.create_table(
        "pii_audit",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("conversation_id", sa.String(128), nullable=True),
        sa.Column("actor", sa.String(128), nullable=True),
        sa.Column("action", sa.String(128), nullable=True),
        sa.Column("at", sa.String(64), nullable=False),
    )

    op.create_table(
        "meta",
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("value", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    for tbl in (
        "meta", "pii_audit", "db_locks", "schema_migrations", "webhook_events",
        "eval_results", "eval_runs", "brand_config", "timeline", "writes",
        "messages", "conversations", "ndr_events", "shipments",
    ):
        op.drop_table(tbl)
