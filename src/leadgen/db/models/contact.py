"""``contacts`` table — decision makers per company, deduplicated by personal LinkedIn URL."""

from datetime import datetime
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from leadgen.db.base import AuditMixin, Base


class Contact(Base, AuditMixin):
    """A person at a company. Agents never overwrite the Hunter email fields."""

    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("companies.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    linkedin_url: Mapped[str] = mapped_column(Text, nullable=False)
    # "linkedin.com/in/<handle>", lower-cased — the dedup key within a company.
    linkedin_url_normalized: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    email_verification_status: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    # Set by the agents every time a run finds this contact; the export only shows recent ones.
    last_found_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (UniqueConstraint("company_id", "linkedin_url_normalized"),)
