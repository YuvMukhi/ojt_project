"""Initial InsightForge app and business schemas.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-07
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.db.models import Base

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text("CREATE SCHEMA IF NOT EXISTS app"))
        op.execute(sa.text("CREATE SCHEMA IF NOT EXISTS business"))
    Base.metadata.create_all(bind=bind)
    if bind.dialect.name == "postgresql":
        op.execute(
            sa.text(
                """
                DO $$
                BEGIN
                    IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'query_ro') THEN
                        GRANT USAGE ON SCHEMA business TO query_ro;
                        GRANT SELECT ON ALL TABLES IN SCHEMA business TO query_ro;
                    END IF;
                END
                $$;
                """
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
