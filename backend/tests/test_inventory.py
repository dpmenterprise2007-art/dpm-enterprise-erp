from decimal import Decimal
import pytest
from app.inventory import stock_after

def test_stock_movements():
    assert stock_after(Decimal("10"), Decimal("5"), "in") == Decimal("15")
    assert stock_after(Decimal("10"), Decimal("5"), "out") == Decimal("5")

@pytest.mark.parametrize("current,quantity,direction", [("2","3","out"),("0","0","in"),("1","1","invalid"),("NaN","1","in")])
def test_invalid_movements(current, quantity, direction):
    with pytest.raises(ValueError):
        stock_after(Decimal(current), Decimal(quantity), direction)
