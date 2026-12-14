"""Initial ERP schema; fresh databases only."""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

def upgrade():
    def s(name, length, nullable=True):
        return sa.Column(name, sa.String(length), nullable=nullable)
    def uid(name="id", primary=True, nullable=False):
        return sa.Column(name, sa.Uuid(), primary_key=primary, nullable=nullable)
    def money(name, precision=18, scale=2):
        return sa.Column(name, sa.Numeric(precision, scale), nullable=False)
    def dt(name, nullable=False):
        return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)
    def active():
        return sa.Column("is_active", sa.Boolean(), nullable=False)
    def stamps():
        return [dt("created_at"), dt("updated_at")]
    for table, addresses in [("customers", ["billing_address", "shipping_address"]), ("vendors", ["address"])]:
        op.create_table(table, uid(), s("display_name",180,False), s("legal_name",180), s("gstin",15), s("phone",20), s("email",254), *[sa.Column(a,sa.Text()) for a in addresses], s("state_code",2), money("opening_balance"), active(), *stamps(), sa.UniqueConstraint("gstin",name=f"uq_{table}_gstin"))
        for col in ["display_name","gstin"]:
            op.create_index(f"ix_{table}_{col}",table,[col])
    op.create_table("items",uid(),s("name",180,False),s("item_type",20,False),s("hsn_sac",8),s("unit",20,False),money("sale_rate"),money("purchase_rate"),money("gst_rate",5),active(),*stamps())
    op.create_index("ix_items_name","items",["name"])
    op.create_table("invoice_sequences",sa.Column("financial_year",sa.String(7),primary_key=True),sa.Column("last_number",sa.Integer(),nullable=False))
    op.create_table("invoices",uid(),s("invoice_number",30),s("status",20,False),dt("invoice_date"),s("financial_year",7,False),uid("customer_id",False),s("customer_name",180,False),s("customer_gstin",15),sa.Column("customer_address",sa.Text()),s("place_of_supply",2,False),s("company_state_code",2,False),*[money(n) for n in ["subtotal","discount_total","taxable_total","cgst_total","sgst_total","igst_total","grand_total"]],sa.Column("notes",sa.Text()),dt("created_at"),dt("posted_at",True),sa.UniqueConstraint("invoice_number",name="uq_invoices_invoice_number"))
    for col in ["invoice_number","status","financial_year","customer_id"]:
        op.create_index(f"ix_invoices_{col}","invoices",[col])
    op.create_table("invoice_lines",uid(),sa.Column("invoice_id",sa.Uuid(),sa.ForeignKey("invoices.id",ondelete="CASCADE"),nullable=False),uid("item_id",False,True),s("description",240,False),s("hsn_sac",8),s("unit",20,False),money("quantity",18,3),*[money(n) for n in ["rate","discount_amount","taxable_value"]],money("gst_rate",5),*[money(n) for n in ["cgst_amount","sgst_amount","igst_amount","line_total"]])
    op.create_index("ix_invoice_lines_invoice_id","invoice_lines",["invoice_id"])
    op.create_table("users",uid(),s("email",254,False),s("full_name",160,False),s("password_hash",255,False),s("role",30,False),active(),*stamps())
    op.create_index("ix_users_email","users",["email"],unique=True)
    op.create_table("leads",uid(),s("contact_name",160,False),s("company_name",180),s("phone",20),s("email",254),s("source",60,False),sa.Column("requirement",sa.Text()),money("estimated_value"),s("status",24,False),dt("follow_up_at",True),sa.Column("score",sa.Integer(),nullable=False),*stamps())
    for col in ["contact_name","company_name","phone","email","status","follow_up_at"]:
        op.create_index(f"ix_leads_{col}","leads",[col])

def downgrade():
    raise RuntimeError("Destructive baseline downgrade disabled; use a disposable database or verified restore")
