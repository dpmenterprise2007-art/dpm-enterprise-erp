from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.routers.accounting import JournalCreate, JournalLineInput, validate_balanced
import uuid


def test_balanced_journal_accepts_equal_debits_and_credits():
    result = validate_balanced([
        (Decimal("1250.50"), Decimal("0")),
        (Decimal("0"), Decimal("1000.00")),
        (Decimal("0"), Decimal("250.50")),
    ])
    assert result == (Decimal("1250.50"), Decimal("1250.50"))


@pytest.mark.parametrize("lines", [
    [(Decimal("100"), Decimal("0"))],
    [(Decimal("100"), Decimal("0")), (Decimal("0"), Decimal("99"))],
    [(Decimal("-1"), Decimal("0")), (Decimal("0"), Decimal("1"))],
    [(Decimal("100"), Decimal("50")), (Decimal("0"), Decimal("50"))],
    [(Decimal("0"), Decimal("0")), (Decimal("0"), Decimal("0"))],
    [(Decimal("10.001"), Decimal("0")), (Decimal("0"), Decimal("10.001"))],
])
def test_invalid_journal_lines_rejected(lines):
    with pytest.raises(ValueError):
        validate_balanced(lines)


def test_api_schema_rejects_unbalanced_journal():
    with pytest.raises(ValidationError):
        JournalCreate(
            reference="JV-TEST-001",
            description="Sample unbalanced entry",
            lines=[
                JournalLineInput(account_id=uuid.uuid4(), debit=Decimal("100")),
                JournalLineInput(account_id=uuid.uuid4(), credit=Decimal("99")),
            ],
        )


def test_api_schema_accepts_balanced_journal():
    payload = JournalCreate(
        reference="JV-TEST-002",
        description="Sample balanced entry",
        lines=[
            JournalLineInput(account_id=uuid.uuid4(), debit=Decimal("100")),
            JournalLineInput(account_id=uuid.uuid4(), credit=Decimal("100")),
        ],
    )
    assert len(payload.lines) == 2


def test_api_schema_rejects_single_line_journal():
    with pytest.raises(ValidationError):
        JournalCreate(
            reference="JV-TEST-SINGLE",
            description="Insufficient journal lines",
            lines=[JournalLineInput(account_id=uuid.uuid4(), debit=Decimal("100"))],
        )


def test_api_schema_rejects_both_debit_and_credit_on_one_line():
    with pytest.raises(ValidationError):
        JournalCreate(
            reference="JV-TEST-INVALID",
            description="Mutually exclusive debit credit",
            lines=[
                JournalLineInput(account_id=uuid.uuid4(), debit=Decimal("100"), credit=Decimal("10")),
                JournalLineInput(account_id=uuid.uuid4(), credit=Decimal("90")),
            ],
        )


@pytest.mark.parametrize("amount", [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")])
def test_nonfinite_journal_amount_rejected(amount):
    with pytest.raises(ValueError, match="finite"):
        validate_balanced([(amount, Decimal("0")), (Decimal("0"), Decimal("1"))])
