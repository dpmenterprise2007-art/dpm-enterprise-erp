from decimal import Decimal

import pytest

from app.routers.projects import calculate_boq_line


def test_boq_cost_plus_markup_and_gst_are_separate():
    result = calculate_boq_line(
        quantity=Decimal("2"),
        unit_rate=Decimal("100.00"),
        unit_cost=Decimal("80.00"),
        overhead_percent=Decimal("10"),
        margin_percent=Decimal("20"),
        gst_percent=Decimal("18"),
    )
    assert result["direct_cost"] == Decimal("160.00")
    assert result["overhead"] == Decimal("16.00")
    assert result["markup"] == Decimal("35.20")
    assert result["taxable"] == Decimal("211.20")
    assert result["gst"] == Decimal("38.02")
    assert result["total"] == Decimal("249.22")


def test_boq_commercial_floor_not_below_explicit_rate():
    result = calculate_boq_line(
        Decimal("2"), Decimal("200"), Decimal("40"),
        Decimal("10"), Decimal("20"), Decimal("18")
    )
    assert result["taxable"] == Decimal("400.00")
    assert result["gst"] == Decimal("72.00")
    assert result["total"] == Decimal("472.00")


@pytest.mark.parametrize("quantity,cost,overhead,margin,gst", [
    ("0", "100", "10", "20", "18"),
    ("1", "-100", "10", "20", "18"),
    ("1", "100", "101", "20", "18"),
    ("1", "100", "10", "101", "18"),
    ("1", "100", "10", "20", "101"),
])
def test_boq_rejects_invalid_quantity_cost_or_percentages(quantity, cost, overhead, margin, gst):
    with pytest.raises(ValueError):
        calculate_boq_line(Decimal(quantity), Decimal("100"), Decimal(cost),
                           Decimal(overhead), Decimal(margin), Decimal(gst))
