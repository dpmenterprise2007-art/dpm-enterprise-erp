from decimal import Decimal
import pytest
from app.gst import calculate_gst

def test_intrastate():
    result = calculate_gst(Decimal("1000"), Decimal("18"), False)
    assert result["cgst"] == result["sgst"] == Decimal("90")
    assert result["igst"] == 0
    assert result["total"] == Decimal("1180")

def test_interstate():
    result = calculate_gst(Decimal("1000"), Decimal("18"), True)
    assert result["igst"] == Decimal("180")
    assert result["cgst"] == result["sgst"] == 0
    assert result["total"] == Decimal("1180")

@pytest.mark.parametrize("value,rate", [("-1","18"),("100","-1"),("100","101"),("NaN","18")])
def test_invalid(value, rate):
    with pytest.raises(ValueError):
        calculate_gst(Decimal(value), Decimal(rate), False)
