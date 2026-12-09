"""Double-entry ledger foundation: draft journals, atomic posting, immutable posted entries.

Not yet connected to sales invoices, payments, GST filings or statutory reporting.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text, Uuid, UniqueConstraint, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship, selectinload

from app.db import Base, get_db
from app.security import get_current_user, require_admin


CENT = Decimal("0.01")


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def as_money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def validate_balanced(lines: list[tuple[Decimal, Decimal]]) -> tuple[Decimal, Decimal]:
    if len(lines) < 2:
        raise ValueError("A journal requires at least two lines")
    debits = credits = Decimal("0.00")
    for debit, credit in lines:
        if not debit.is_finite() or not credit.is_finite():
            raise ValueError("Journal amounts must be finite")
        if debit < 0 or credit < 0:
            raise ValueError("Negative journal amounts are not allowed")
        if (debit > 0) == (credit > 0):
            raise ValueError("Each line must have exactly one positive debit or credit")
        if debit != as_money(debit) or credit != as_money(credit):
            raise ValueError("Journal amounts must have at most two decimal places")
        debits += debit
        credits += credit
    if debits != credits:
        raise ValueError("Journal debits and credits must balance")
    return debits, credits


class LedgerAccount(Base):
    __tablename__ = "erp_ledger_accounts"
    __table_args__ = (UniqueConstraint("code", name="uq_erp_account_code"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)


class Journal(Base):
    __tablename__ = "erp_journals"
    __table_args__ = (UniqueConstraint("reference", name="uq_erp_journal_reference"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    reference: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=now_utc)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    posted_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    lines: Mapped[list["JournalLine"]] = relationship(back_populates="journal", cascade="all, delete-orphan")


class JournalLine(Base):
    __tablename__ = "erp_journal_lines"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    journal_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("erp_journals.id"), nullable=False, index=True)
    account_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("erp_ledger_accounts.id"), nullable=False)
    debit: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    credit: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    journal: Mapped[Journal] = relationship(back_populates="lines")


class AccountInput(BaseModel):
    code: str = Field(min_length=1, max_length=24, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=1, max_length=180)
    category: str = Field(pattern=r"^(asset|liability|equity|income|expense)$")


class AccountRead(AccountInput):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    is_active: bool


class JournalLineInput(BaseModel):
    account_id: uuid.UUID
    debit: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=18, decimal_places=2)
    credit: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=18, decimal_places=2)


class JournalCreate(BaseModel):
    reference: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=300)
    lines: list[JournalLineInput] = Field(min_length=2, max_length=200)

    @model_validator(mode="after")
    def check_balance(self):
        try:
            validate_balanced([(line.debit, line.credit) for line in self.lines])
        except ValueError as exc:
            raise ValueError(str(exc)) from exc
        return self


class JournalLineRead(JournalLineInput):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID


class JournalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    reference: str
    description: str
    status: str
    created_at: datetime
    posted_at: datetime | None
    posted_by: uuid.UUID | None
    lines: list[JournalLineRead]


# Accounting posting and posting-status visibility are admin-only until richer RBAC is implemented.
router = APIRouter(prefix="/api/v1/accounting", tags=["Accounting Foundation"],
                   dependencies=[Depends(require_admin)])


@router.post("/accounts", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
def create_account(payload: AccountInput, db: Session = Depends(get_db)):
    if db.scalar(select(LedgerAccount.id).where(LedgerAccount.code == payload.code)) is not None:
        raise HTTPException(status_code=409, detail="Account code already exists")
    account = LedgerAccount(**payload.model_dump())
    db.add(account)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Account could not be created due to a data conflict") from exc
    db.refresh(account)
    return account


@router.get("/accounts", response_model=list[AccountRead])
def list_accounts(db: Session = Depends(get_db)):
    return db.scalars(select(LedgerAccount).order_by(LedgerAccount.code).limit(500)).all()


@router.post("/journals", response_model=JournalRead, status_code=status.HTTP_201_CREATED)
def create_journal(payload: JournalCreate, db: Session = Depends(get_db)):
    if db.scalar(select(Journal.id).where(Journal.reference == payload.reference)) is not None:
        raise HTTPException(status_code=409, detail="Journal reference already exists")
    account_ids = {line.account_id for line in payload.lines}
    accounts = db.scalars(select(LedgerAccount).where(LedgerAccount.id.in_(account_ids))).all()
    if len(accounts) != len(account_ids) or any(not account.is_active for account in accounts):
        raise HTTPException(status_code=422, detail="Every journal account must exist and be active")
    record = Journal(reference=payload.reference, description=payload.description,
                     lines=[JournalLine(**line.model_dump()) for line in payload.lines])
    db.add(record)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Journal could not be created due to a data conflict") from exc
    return db.scalar(select(Journal).options(selectinload(Journal.lines)).where(Journal.id == record.id))


@router.get("/journals/{journal_id}", response_model=JournalRead)
def get_journal(journal_id: uuid.UUID, db: Session = Depends(get_db)):
    record = db.scalar(select(Journal).options(selectinload(Journal.lines)).where(Journal.id == journal_id))
    if record is None:
        raise HTTPException(status_code=404, detail="Journal not found")
    return record


@router.post("/journals/{journal_id}/post", response_model=JournalRead)
def post_journal(journal_id: uuid.UUID, db: Session = Depends(get_db),
                 user=Depends(get_current_user)):
    # Obtain a consistent snapshot before the conditional transition below.
    # SQLite preview offers no row-level FOR UPDATE; production must use
    # a transactional database, explicit migrations and concurrency tests.
    record = db.scalar(select(Journal).options(selectinload(Journal.lines)).
                       where(Journal.id == journal_id).with_for_update())
    if record is None:
        raise HTTPException(status_code=404, detail="Journal not found")
    if record.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft journals can be posted")
    try:
        validate_balanced([(line.debit, line.credit) for line in record.lines])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    # Recheck account activation at time of posting to avoid posting to disabled accounts.
    ids = {line.account_id for line in record.lines}
    accounts = db.scalars(select(LedgerAccount).where(LedgerAccount.id.in_(ids))).all()
    if len(accounts) != len(ids) or any(not account.is_active for account in accounts):
        raise HTTPException(status_code=422, detail="Journal contains an inactive or missing account")
    # Compare-and-swap prevents a second poster from silently approving the
    # same draft. All operations commit in one transaction.
    db.expire(record, ["status", "posted_at", "posted_by"])
    transition = db.execute(
        update(Journal).where(Journal.id == journal_id, Journal.status == "draft")
        .values(status="posted", posted_at=now_utc(), posted_by=user.id)
    )
    if transition.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Journal was already posted or changed")
    db.commit()
    return db.scalar(select(Journal).options(selectinload(Journal.lines)).
                     where(Journal.id == journal_id))


@router.get("/trial-balance")
def trial_balance(db: Session = Depends(get_db)):
    """Preview report from *posted* journals only; never recognizes draft entries."""
    journals = db.scalars(select(Journal).options(selectinload(Journal.lines)).
                          where(Journal.status == "posted")).all()
    totals: dict[uuid.UUID, Decimal] = {}
    for journal in journals:
        for line in journal.lines:
            totals[line.account_id] = totals.get(line.account_id, Decimal("0.00")) + line.debit - line.credit
    accounts = db.scalars(select(LedgerAccount).order_by(LedgerAccount.code)).all()
    rows = [{"code": account.code, "name": account.name, "category": account.category,
             "debit": max(Decimal("0.00"), totals.get(account.id, Decimal("0.00"))),
             "credit": max(Decimal("0.00"), -totals.get(account.id, Decimal("0.00")))}
            for account in accounts]
    return {"currency": "INR", "rows": rows,
            "total_debit": sum((row["debit"] for row in rows), Decimal("0.00")),
            "total_credit": sum((row["credit"] for row in rows), Decimal("0.00"))}


@router.get("/financial-statements")
def financial_statements(db: Session = Depends(get_db)):
    """Cumulative posted-ledger statements, not statutory period reports."""
    report = trial_balance(db)
    groups = {key: [] for key in ("asset", "liability", "equity", "income", "expense")}
    totals = {key: Decimal("0.00") for key in groups}
    for row in report["rows"]:
        category = row["category"]
        amount = row["debit"] - row["credit"]
        if category in ("liability", "equity", "income"):
            amount = -amount
        groups[category].append({"code": row["code"], "name": row["name"], "amount": amount})
        totals[category] += amount
    profit = totals["income"] - totals["expense"]
    return {"currency": "INR", "basis": "all posted journals",
            "profit_and_loss": {"income": groups["income"], "expenses": groups["expense"],
                                "total_income": totals["income"], "total_expenses": totals["expense"],
                                "net_profit": profit},
            "balance_sheet": {"assets": groups["asset"], "liabilities": groups["liability"],
                              "equity": groups["equity"], "total_assets": totals["asset"],
                              "total_liabilities": totals["liability"], "ledger_equity": totals["equity"],
                              "unclosed_profit": profit,
                              "difference": totals["asset"] - totals["liability"] - totals["equity"] - profit}}


@router.get("/gst/sales-register")
def gst_sales_register(start: datetime, end: datetime, db: Session = Depends(get_db)):
    """Issued sales invoices in a half-open date interval; not a statutory return."""
    from app.models import Invoice
    if start >= end:
        raise HTTPException(status_code=422, detail="Start must precede end")
    invoices = db.scalars(select(Invoice).where(
        Invoice.status == "issued", Invoice.invoice_date >= start,
        Invoice.invoice_date < end).order_by(Invoice.invoice_date, Invoice.id)).all()
    fields = ("taxable_total", "cgst_total", "sgst_total", "igst_total", "grand_total")
    rows = [{"invoice_number": i.invoice_number, "invoice_date": i.invoice_date,
             "customer_gstin": i.customer_gstin, "place_of_supply": i.place_of_supply,
             **{field: getattr(i, field) for field in fields}} for i in invoices]
    return {"start": start, "end_exclusive": end, "currency": "INR", "rows": rows,
            "totals": {field: sum((row[field] for row in rows), Decimal("0.00")) for field in fields}}


@router.post("/journals/{journal_id}/reverse", response_model=JournalRead)
def reverse_journal(journal_id: uuid.UUID, db: Session = Depends(get_db),
                    user=Depends(get_current_user)):
    from sqlalchemy.exc import IntegrityError
    original = db.scalar(select(Journal).options(selectinload(Journal.lines)).
                         where(Journal.id == journal_id).with_for_update())
    if original is None:
        raise HTTPException(status_code=404, detail="Journal not found")
    if original.status != "posted" or original.reference.startswith("REV:"):
        raise HTTPException(status_code=409, detail="Only original posted journals can be reversed")
    reference = f"REV:{original.id}"
    if db.scalar(select(Journal.id).where(Journal.reference == reference)):
        raise HTTPException(status_code=409, detail="Journal already reversed")
    lines = [JournalLine(account_id=line.account_id, debit=line.credit, credit=line.debit)
             for line in original.lines]
    validate_balanced([(line.debit, line.credit) for line in lines])
    reversal = Journal(reference=reference, description=f"Reversal of {original.reference}",
                       status="posted", posted_at=now_utc(), posted_by=user.id, lines=lines)
    db.add(reversal)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Reversal conflict") from exc
    db.refresh(reversal)
    return reversal


@router.get("/gst/ledger-reconciliation")
def gst_ledger_reconciliation(start: datetime, end: datetime,
                              cgst_code: str, sgst_code: str, igst_code: str,
                              db: Session = Depends(get_db)):
    """Compare issued sales tax against designated output-tax ledger accounts.
    Differences require review; this is not a GST return or filing.
    """
    codes = {"cgst_total": cgst_code, "sgst_total": sgst_code, "igst_total": igst_code}
    if len(set(codes.values())) != 3:
        raise HTTPException(status_code=422, detail="Three distinct output tax accounts required")
    register = gst_sales_register(start, end, db)
    accounts = db.scalars(select(LedgerAccount).where(LedgerAccount.code.in_(list(codes.values())))).all()
    by_code = {account.code: account for account in accounts}
    if len(by_code) != 3 or any(a.category != "liability" for a in accounts):
        raise HTTPException(status_code=422, detail="Output tax liability accounts required")
    journals = db.scalars(select(Journal).options(selectinload(Journal.lines)).where(
        Journal.status == "posted", Journal.posted_at >= start, Journal.posted_at < end)).all()
    totals = {a.id: Decimal("0.00") for a in accounts}
    for journal in journals:
        for line in journal.lines:
            if line.account_id in totals:
                totals[line.account_id] += line.credit - line.debit
    rows = []
    for field, code in codes.items():
        sales = register["totals"][field]
        ledger = totals[by_code[code].id]
        rows.append({"tax": field, "account": code, "sales_register": sales,
                     "ledger_net_credit": ledger, "difference": sales - ledger})
    return {"currency": "INR", "rows": rows,
            "matched": all(row["difference"] == 0 for row in rows),
            "basis": "invoice date versus journal posting date"}


class InvoiceLedgerMapping(BaseModel):
    receivable_code: str
    revenue_code: str
    cgst_code: str
    sgst_code: str
    igst_code: str

@router.post("/invoices/{invoice_id}/post-ledger", response_model=JournalRead)
def post_invoice_ledger(invoice_id: uuid.UUID, mapping: InvoiceLedgerMapping,
                        db: Session = Depends(get_db), user=Depends(get_current_user)):
    from app.models import Invoice
    from sqlalchemy.exc import IntegrityError
    invoice = db.scalar(select(Invoice).where(Invoice.id == invoice_id).with_for_update())
    if invoice is None:
        raise HTTPException(status_code=404, detail="Invoice not found")
    if invoice.status != "issued":
        raise HTTPException(status_code=409, detail="Invoice must be issued")
    reference = f"INV:{invoice.id}"
    existing = db.scalar(select(Journal).where(Journal.reference == reference))
    if existing is not None:
        return existing
    specs = [(mapping.receivable_code, "asset", invoice.grand_total, Decimal("0")),
             (mapping.revenue_code, "income", Decimal("0"), invoice.taxable_total),
             (mapping.cgst_code, "liability", Decimal("0"), invoice.cgst_total),
             (mapping.sgst_code, "liability", Decimal("0"), invoice.sgst_total),
             (mapping.igst_code, "liability", Decimal("0"), invoice.igst_total)]
    codes = [s[0] for s in specs]
    if len(set(codes)) != len(codes):
        raise HTTPException(status_code=422, detail="Distinct ledger accounts required")
    accounts = {a.code: a for a in db.scalars(select(LedgerAccount).where(
        LedgerAccount.code.in_(codes))).all()}
    lines = []
    for code, category, debit, credit in specs:
        account = accounts.get(code)
        if account is None or not account.is_active or account.category != category:
            raise HTTPException(status_code=422, detail=f"Invalid ledger account: {code}")
        if debit or credit:
            lines.append(JournalLine(account_id=account.id, debit=debit, credit=credit))
    try:
        validate_balanced([(line.debit, line.credit) for line in lines])
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    journal = Journal(reference=reference, description=f"Sales invoice {invoice.invoice_number}",
                      status="posted", posted_at=now_utc(), posted_by=user.id, lines=lines)
    db.add(journal)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Invoice ledger posting conflict") from exc
    db.refresh(journal)
    return journal


@router.get("/gst/output-tax-summary")
def gst_output_tax_summary(start: datetime, end: datetime, db: Session = Depends(get_db)):
    """Internal outward supply summary for return preparation; not filing-ready."""
    register = gst_sales_register(start, end, db)
    groups = {}
    for row in register["rows"]:
        key = (row["place_of_supply"], "registered" if row["customer_gstin"] else "unregistered")
        if key not in groups:
            groups[key] = {"place_of_supply": key[0], "customer_type": key[1],
                           "invoice_count": 0, **{field: Decimal("0.00") for field in register["totals"]}}
        group = groups[key]
        group["invoice_count"] += 1
        for field in register["totals"]:
            group[field] += row[field]
    return {"start": start, "end_exclusive": end, "currency": "INR",
            "groups": list(groups.values()), "totals": register["totals"],
            "filing_ready": False,
            "limitations": ["Credit and debit notes, exemptions, reverse charge and ITC require separate reconciliation."]}
