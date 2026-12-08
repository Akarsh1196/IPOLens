"""Database tables (SQLite through SQLAlchemy).

Beginner note: each class below is one table. A "row" is one object.
"""

from datetime import UTC, date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Company(Base):
    __tablename__ = "companies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    documents: Mapped[list["Document"]] = relationship(back_populates="company", cascade="all, delete-orphan")


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"))
    doc_type: Mapped[str] = mapped_column(String(40))  # drhp | rhp | annual_report | results
    fiscal_year: Mapped[str] = mapped_column(String(10), default="")
    stored_name: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued|running|done|failed
    progress: Mapped[int] = mapped_column(Integer, default=0)  # 0-100
    message: Mapped[str] = mapped_column(Text, default="")
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    company: Mapped[Company] = relationship(back_populates="documents")


class Page(Base):
    """Full text of each page, kept so the UI can show the cited source page."""

    __tablename__ = "pages"
    id: Mapped[int] = mapped_column(primary_key=True)
    doc_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    page: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)


class TableRow(Base):
    """One row of a table found by pdfplumber, with its page number."""

    __tablename__ = "table_rows"
    id: Mapped[int] = mapped_column(primary_key=True)
    doc_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    page: Mapped[int] = mapped_column(Integer)
    table_idx: Mapped[int] = mapped_column(Integer)
    row_idx: Mapped[int] = mapped_column(Integer)
    cells: Mapped[list] = mapped_column(JSON)


class Financial(Base):
    """One extracted number. `status` is 'auto' until a human verifies it."""

    __tablename__ = "financials"
    __table_args__ = (UniqueConstraint("company_id", "metric", "fiscal_year", name="uq_fin"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    doc_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"), nullable=True)
    metric: Mapped[str] = mapped_column(String(40))
    fiscal_year: Mapped[str] = mapped_column(String(10), default="")  # "FY2024" or "" if not yearly
    value: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(30), default="")  # original unit, e.g. "INR lakh"
    source_page: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(10), default="auto")  # auto | verified
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class IPODetail(Base):
    __tablename__ = "ipo_details"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), unique=True)
    price_lower: Mapped[float | None] = mapped_column(Float, nullable=True)
    price_upper: Mapped[float | None] = mapped_column(Float, nullable=True)
    lot_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    open_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    close_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    allotment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    listing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    issue_size_cr: Mapped[float | None] = mapped_column(Float, nullable=True)  # INR crore
    category: Mapped[str] = mapped_column(String(20), default="mainboard")  # mainboard | sme
    status: Mapped[str] = mapped_column(String(20), default="upcoming")  # upcoming|open|closed|listed
    source: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )  # "manual" or the site it was fetched from


class GMPEntry(Base):
    __tablename__ = "gmp_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    on_date: Mapped[date] = mapped_column(Date)
    gmp: Mapped[float] = mapped_column(Float)  # INR per share (can be negative)
    source: Mapped[str] = mapped_column(String(100), default="manual")
    note: Mapped[str] = mapped_column(Text, default="")


class ListingOutcome(Base):
    __tablename__ = "listing_outcomes"
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), unique=True)
    listing_price: Mapped[float] = mapped_column(Float)
    day1_close: Mapped[float | None] = mapped_column(Float, nullable=True)


class EvalRun(Base):
    __tablename__ = "eval_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    summary: Mapped[dict] = mapped_column(JSON, default=dict)  # {suite: {metric: value}}
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    report: Mapped[dict] = mapped_column(JSON, default=dict)  # includes per-case failures
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)


class LLMUsage(Base):
    """Per-day counter used by the cost guard."""

    __tablename__ = "llm_usage"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    calls: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
