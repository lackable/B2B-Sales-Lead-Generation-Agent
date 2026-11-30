"""``runs`` table — one row per agent run (the shortlister plus its LinkedIn step)."""

from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from leadgen.db.base import AuditMixin, Base


class Run(Base, AuditMixin):
    """A run, keyed by the ``run_id`` the API already hands to the agents (``PIPELINE_RUN_ID``)."""

    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    __table_args__ = (CheckConstraint("status IN ('running', 'done', 'error')", name="status_valid"),)
