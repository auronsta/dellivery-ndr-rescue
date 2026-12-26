"""Multi-tenant composite (tenant_key_hash, awb) isolation preserving all existing records.

Revision ID: 0002_tenant_isolation
Revises: 0001_initial_schema
Create Date: 2026-12-26 11:20:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0002_tenant_isolation"
down_revision: Union[str, Sequence[str], None] = "0001_initial_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    dialect = bind.dialect.name

    # 1. Add tenant_key_hash columns with safe server_default='default' so existing rows are preserved
    for tbl in ("shipments", "ndr_events", "conversations", "writes", "timeline"):
        cols = {c["name"] for c in insp.get_columns(tbl)}
        if "tenant_key_hash" not in cols:
            op.add_column(tbl, sa.Column("tenant_key_hash", sa.String(64), nullable=False, server_default=sa.text("'default'")))

    if dialect == "sqlite":
        # SQLite requires batch table rebuild for composite PK/FK updates
        with op.batch_alter_table("conversations") as batch_op:
            batch_op.create_foreign_key(
                "fk_conv_shipment_tenant",
                "shipments",
                ["tenant_key_hash", "awb"],
                ["tenant_key_hash", "awb"],
                ondelete="CASCADE",
            )
        with op.batch_alter_table("ndr_events") as batch_op:
            batch_op.drop_constraint("pk_ndr_events" if False else None, type_="primary") if False else None
            batch_op.create_primary_key("pk_ndr_events_tenant", ["tenant_key_hash", "ndr_id"])
            batch_op.create_foreign_key(
                "fk_ndr_shipment_tenant",
                "shipments",
                ["tenant_key_hash", "awb"],
                ["tenant_key_hash", "awb"],
                ondelete="CASCADE",
            )
        with op.batch_alter_table("shipments") as batch_op:
            batch_op.create_primary_key("pk_shipments_tenant", ["tenant_key_hash", "awb"])
    else:
        # PostgreSQL: drop existing single-column FKs, upgrade PKs, recreate composite FKs
        for tbl in ("ndr_events", "conversations"):
            for fk in insp.get_foreign_keys(tbl):
                if fk.get("referred_table") == "shipments" and fk.get("name"):
                    op.drop_constraint(fk["name"], tbl, type_="foreignkey")

        for tbl, cols in (("ndr_events", ["tenant_key_hash", "ndr_id"]), ("shipments", ["tenant_key_hash", "awb"])):
            pk = insp.get_pk_constraint(tbl)
            if pk and pk.get("name"):
                op.drop_constraint(pk["name"], tbl, type_="primary")
            op.create_primary_key(f"pk_{tbl}_tenant", tbl, cols)

        op.create_foreign_key(
            "fk_ndr_shipment_tenant",
            "ndr_events",
            "shipments",
            ["tenant_key_hash", "awb"],
            ["tenant_key_hash", "awb"],
            ondelete="CASCADE",
        )
        op.create_foreign_key(
            "fk_conv_shipment_tenant",
            "conversations",
            "shipments",
            ["tenant_key_hash", "awb"],
            ["tenant_key_hash", "awb"],
            ondelete="CASCADE",
        )

    for idx_name, tbl, cols in (
        ("idx_ndr_tenant_awb", "ndr_events", ["tenant_key_hash", "awb"]),
        ("idx_writes_tenant_awb", "writes", ["tenant_key_hash", "awb"]),
        ("idx_tl_tenant_awb", "timeline", ["tenant_key_hash", "awb", "at"]),
    ):
        existing_idx = {i["name"] for i in insp.get_indexes(tbl)}
        if idx_name not in existing_idx:
            op.create_index(idx_name, tbl, cols)


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    dialect = bind.dialect.name

    for idx_name, tbl in (
        ("idx_tl_tenant_awb", "timeline"),
        ("idx_writes_tenant_awb", "writes"),
        ("idx_ndr_tenant_awb", "ndr_events"),
    ):
        existing_idx = {i["name"] for i in insp.get_indexes(tbl)}
        if idx_name in existing_idx:
            op.drop_index(idx_name, table_name=tbl)

    if dialect != "sqlite":
        for tbl in ("ndr_events", "conversations"):
            for fk in insp.get_foreign_keys(tbl):
                if fk.get("referred_table") == "shipments" and fk.get("name"):
                    op.drop_constraint(fk["name"], tbl, type_="foreignkey")

        for tbl, pk_cols in (("ndr_events", ["ndr_id"]), ("shipments", ["awb"])):
            pk = insp.get_pk_constraint(tbl)
            if pk and pk.get("name"):
                op.drop_constraint(pk["name"], tbl, type_="primary")
            op.create_primary_key(f"{tbl}_pkey", tbl, pk_cols)

        op.create_foreign_key("ndr_events_awb_fkey", "ndr_events", "shipments", ["awb"], ["awb"], ondelete="CASCADE")
        op.create_foreign_key("conversations_awb_fkey", "conversations", "shipments", ["awb"], ["awb"], ondelete="CASCADE")

    for tbl in ("timeline", "writes", "conversations", "ndr_events", "shipments"):
        cols = {c["name"] for c in insp.get_columns(tbl)}
        if "tenant_key_hash" in cols:
            op.drop_column(tbl, "tenant_key_hash")
