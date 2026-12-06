from decimal import Decimal, ROUND_HALF_UP

CENT = Decimal("0.01")

def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)

def calculate_gst(taxable: Decimal, rate: Decimal, interstate: bool) -> dict:
    """Standard forward-charge calculation; supply classification is caller's responsibility."""
    if not taxable.is_finite() or not rate.is_finite() or taxable < 0 or rate < 0 or rate > 100:
        raise ValueError("Invalid taxable value or tax rate")
    taxable = money(taxable)
    zero = Decimal("0.00")
    if interstate:
        igst, cgst, sgst = money(taxable * rate / 100), zero, zero
    else:
        cgst = sgst = money(taxable * rate / 200)
        igst = zero
    return {"taxable": taxable, "cgst": cgst, "sgst": sgst, "igst": igst,
            "total": taxable + cgst + sgst + igst}
