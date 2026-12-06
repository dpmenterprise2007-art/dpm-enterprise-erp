"""Project and BOQ draft workflow. No posting to inventory, accounts, or GST returns."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text, Uuid, select
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship, selectinload

from app.db import Base, get_db
from app.models import Customer
from app.security import get_current_user, require_admin


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


CENT = Decimal("0.01")
HUNDRED = Decimal("100")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def calculate_boq_line(
    quantity: Decimal, unit_rate: Decimal, unit_cost: Decimal,
    overhead_percent: Decimal, margin_percent: Decimal, gst_percent: Decimal,
) -> dict[str, Decimal]:
    """Cost-plus model; margin % is a markup on cost, not net sales margin."""
    inputs = (quantity, unit_rate, unit_cost, overhead_percent, margin_percent, gst_percent)
    if quantity <= 0 or any(value < 0 for value in inputs):
        raise ValueError("Quantity must be positive and monetary inputs nonnegative")
    if overhead_percent > HUNDRED or margin_percent > HUNDRED or gst_percent > HUNDRED:
        raise ValueError("Percentages must not exceed 100")
    direct_cost = money(quantity * unit_cost)
    overhead = money(direct_cost * overhead_percent / HUNDRED)
    cost_with_overhead = direct_cost + overhead
    markup = money(cost_with_overhead * margin_percent / HUNDRED)
    # Rate is an explicit commercial floor; estimated costs are never shown as offers.
    taxable = max(money(quantity * unit_rate), money(cost_with_overhead + markup))
    gst = money(taxable * gst_percent / HUNDRED)
    return {"direct_cost": direct_cost, "overhead": overhead, "markup": markup,
            "taxable": taxable, "gst": gst, "total": taxable + gst}


class Project(Base):
    __tablename__ = "erp_projects"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    customer_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("customers.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    site_address: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="planning", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    boqs: Mapped[list["BOQ"]] = relationship(back_populates="project")


class BOQ(Base):
    __tablename__ = "erp_boqs"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("erp_projects.id"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    revision: Mapped[int] = mapped_column(default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True))
    project: Mapped[Project] = relationship(back_populates="boqs")
    lines: Mapped[list["BOQLine"]] = relationship(back_populates="boq", cascade="all, delete-orphan")


class BOQLine(Base):
    __tablename__ = "erp_boq_lines"
    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    boq_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("erp_boqs.id"), nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    unit: Mapped[str] = mapped_column(String(20), default="NOS", nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    unit_rate: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    overhead_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    margin_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    gst_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    taxable: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    gst: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    total: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    boq: Mapped[BOQ] = relationship(back_populates="lines")


class ProjectInput(BaseModel):
    customer_id: uuid.UUID
    title: str = Field(min_length=1, max_length=200)
    site_address: str | None = None


class ProjectRead(ProjectInput):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    status: str
    created_at: datetime


class BOQLineInput(BaseModel):
    description: str = Field(min_length=1, max_length=240)
    unit: str = Field(default="NOS", max_length=20)
    quantity: Decimal = Field(gt=0, max_digits=18, decimal_places=3)
    unit_rate: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    unit_cost: Decimal = Field(ge=0, max_digits=18, decimal_places=2)
    overhead_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    margin_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100)
    gst_percent: Decimal = Field(default=Decimal("0"), ge=0, le=100)


class BOQInput(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    lines: list[BOQLineInput] = Field(min_length=1, max_length=250)


class BOQLineRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    description: str
    unit: str
    quantity: Decimal
    unit_rate: Decimal
    unit_cost: Decimal
    overhead_percent: Decimal
    margin_percent: Decimal
    gst_percent: Decimal
    taxable: Decimal
    gst: Decimal
    total: Decimal


class BOQRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    title: str
    revision: int
    status: str
    created_at: datetime
    approved_at: datetime | None
    lines: list[BOQLineRead]


# Cost and margin details are commercially sensitive: admin-only until field-level RBAC is implemented.
router = APIRouter(prefix="/api/v1", tags=["Projects and BOQ"], dependencies=[Depends(require_admin)])


@router.post("/projects", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectInput, db: Session = Depends(get_db)):
    customer = db.get(Customer, payload.customer_id)
    if customer is None or not customer.is_active:
        raise HTTPException(status_code=404, detail="Active customer not found")
    row = Project(**payload.model_dump())
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


@router.get("/projects", response_model=list[ProjectRead])
def list_projects(db: Session = Depends(get_db)):
    return db.scalars(select(Project).order_by(Project.created_at.desc()).limit(200)).all()


@router.post("/projects/{project_id}/boqs", response_model=BOQRead, status_code=status.HTTP_201_CREATED)
def create_boq(project_id: uuid.UUID, payload: BOQInput, db: Session = Depends(get_db)):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    prepared = []
    for line in payload.lines:
        values = calculate_boq_line(line.quantity, line.unit_rate, line.unit_cost,
                                    line.overhead_percent, line.margin_percent, line.gst_percent)
        prepared.append(BOQLine(**line.model_dump(), taxable=values["taxable"],
                                gst=values["gst"], total=values["total"]))
    row = BOQ(project_id=project_id, title=payload.title, lines=prepared)
    db.add(row)
    db.commit()
    return db.scalar(select(BOQ).options(selectinload(BOQ.lines)).where(BOQ.id == row.id))


@router.get("/projects/{project_id}/boqs", response_model=list[BOQRead])
def list_boqs(project_id: uuid.UUID, db: Session = Depends(get_db)):
    if db.get(Project, project_id) is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return db.scalars(select(BOQ).options(selectinload(BOQ.lines)).where(BOQ.project_id == project_id).order_by(BOQ.created_at.desc())).all()


@router.get("/boqs/{boq_id}/summary")
def boq_summary(boq_id: uuid.UUID, db: Session = Depends(get_db)):
    row = db.scalar(select(BOQ).options(selectinload(BOQ.lines)).where(BOQ.id == boq_id))
    if row is None:
        raise HTTPException(status_code=404, detail="BOQ not found")
    return {"id": row.id, "status": row.status, "currency": "INR",
            "taxable_total": money(sum((x.taxable for x in row.lines), Decimal("0"))),
            "gst_total": money(sum((x.gst for x in row.lines), Decimal("0"))),
            "grand_total": money(sum((x.total for x in row.lines), Decimal("0")))}


@router.post("/boqs/{boq_id}/approve", response_model=BOQRead, dependencies=[Depends(require_admin)])
def approve_boq(boq_id: uuid.UUID, db: Session = Depends(get_db), user=Depends(get_current_user)):
    row = db.scalar(select(BOQ).options(selectinload(BOQ.lines)).where(BOQ.id == boq_id).with_for_update())
    if row is None:
        raise HTTPException(status_code=404, detail="BOQ not found")
    if row.status != "draft":
        raise HTTPException(status_code=409, detail="Only draft BOQs may be approved")
    row.status = "approved"
    row.approved_at = utc_now()
    row.approved_by = user.id
    db.commit()
    db.refresh(row)
    return row
