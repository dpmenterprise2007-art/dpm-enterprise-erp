from decimal import Decimal

def stock_after(current: Decimal, quantity: Decimal, direction: str) -> Decimal:
    if not current.is_finite() or not quantity.is_finite() or current < 0 or quantity <= 0:
        raise ValueError("Invalid stock quantity")
    if direction not in ("in", "out"):
        raise ValueError("Invalid movement direction")
    result = current + quantity if direction == "in" else current - quantity
    if result < 0:
        raise ValueError("Insufficient stock")
    return result
