"""Business logic of the lab tools.

Design (DECISION_LOG D2-b): the rules live here, in versioned Python methods
that run with the calling user's rights. A server action is only a thin
adapter that reads the arguments and calls one method, so the same logic can
be exposed through odooclaw_mcp (/mcp) and, once verified on Enterprise, as
a native AI tool. No sudo(): Odoo applies ACLs, record rules and company
restrictions of the user bound to the MCP key.
"""
import functools

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError

MAX_LIMIT = 20


def lab_tool(method):
    """Turn expected errors into a structured, non-leaking answer."""

    @functools.wraps(method)
    def wrapper(self, params=None):
        params = params if isinstance(params, dict) else {}
        try:
            return {"ok": True, "tool": method.__name__, **method(self, params)}
        except AccessError:
            return {"ok": False, "tool": method.__name__, "error": "access_denied"}
        except (UserError, ValidationError, ValueError, TypeError) as exc:
            return {"ok": False, "tool": method.__name__, "error": "invalid_request", "detail": str(exc)[:200]}

    return wrapper


class ErplexiaLabTools(models.AbstractModel):
    _name = "erplexia.lab.tools"
    _description = "ERPLEXIA lab read-only tools"

    # ------------------------------------------------------------ helpers
    @api.model
    def _limit(self, params):
        value = params.get("limit", 10)
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError("limit must be an integer")
        return max(1, min(value, MAX_LIMIT))

    @api.model
    def _text(self, params, key, required=True):
        value = params.get(key)
        if value is None and not required:
            return ""
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} must be a non-empty string")
        return value.strip()[:100]

    @api.model
    def _record_id(self, params, key):
        value = params.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            raise ValueError(f"{key} must be a positive integer")
        return value

    @api.model
    def _browse_readable(self, model, record_id):
        record = self.env[model].browse(record_id).exists()
        if not record:
            raise ValueError(f"{model} {record_id} not found")
        record.check_access("read")
        return record

    @api.model
    def _money(self, amount, currency):
        return {"amount": currency.round(amount) if currency else amount, "currency": currency.name if currency else None}

    # ------------------------------------------------------------ tools
    @api.model
    @lab_tool
    def partner_search(self, params):
        query = self._text(params, "query")
        partners = self.env["res.partner"].search(
            ["|", "|", ("name", "ilike", query), ("vat", "ilike", query), ("ref", "=", query)],
            limit=self._limit(params), order="name",
        )
        return {"count": len(partners), "partners": [
            {"id": p.id, "name": p.display_name, "vat": p.vat or None, "company": p.company_id.name or None}
            for p in partners
        ]}

    @api.model
    @lab_tool
    def partner_credit(self, params):
        partner = self._browse_readable("res.partner", self._record_id(params, "partner_id")).commercial_partner_id
        currency = self.env.company.currency_id
        return {"partner": {"id": partner.id, "name": partner.display_name},
                "receivable": self._money(partner.credit, currency),
                "payable": self._money(partner.debit, currency),
                "credit_limit": self._money(partner.credit_limit, currency) if partner.use_partner_credit_limit else None,
                "company": self.env.company.name}

    @api.model
    @lab_tool
    def partner_open_invoices(self, params):
        partner = self._browse_readable("res.partner", self._record_id(params, "partner_id")).commercial_partner_id
        moves = self.env["account.move"].search([
            ("commercial_partner_id", "=", partner.id), ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"), ("payment_state", "in", ("not_paid", "partial")),
        ], limit=self._limit(params), order="invoice_date_due, id")
        today = fields.Date.context_today(self)
        return {"partner": partner.display_name, "count": len(moves), "invoices": [
            {"id": m.id, "name": m.name, "due": fields.Date.to_string(m.invoice_date_due) if m.invoice_date_due else None,
             "overdue": bool(m.invoice_date_due and m.invoice_date_due < today),
             "residual": self._money(m.amount_residual, m.currency_id)}
            for m in moves
        ]}

    @api.model
    @lab_tool
    def invoice_status(self, params):
        name = self._text(params, "name")
        move = self.env["account.move"].search([("name", "=", name), ("move_type", "in", ("out_invoice", "out_refund"))], limit=1)
        if not move:
            return {"found": False}
        return {"found": True, "id": move.id, "name": move.name, "state": move.state,
                "payment_state": move.payment_state, "partner": move.partner_id.display_name,
                "total": self._money(move.amount_total, move.currency_id),
                "residual": self._money(move.amount_residual, move.currency_id)}

    @api.model
    @lab_tool
    def sale_order_status(self, params):
        name = self._text(params, "name")
        order = self.env["sale.order"].search([("name", "=", name)], limit=1)
        if not order:
            return {"found": False}
        return {"found": True, "id": order.id, "name": order.name, "state": order.state,
                "invoice_status": order.invoice_status, "partner": order.partner_id.display_name,
                "date_order": fields.Datetime.to_string(order.date_order),
                "total": self._money(order.amount_total, order.currency_id)}

    @api.model
    @lab_tool
    def partner_sale_orders(self, params):
        partner = self._browse_readable("res.partner", self._record_id(params, "partner_id")).commercial_partner_id
        orders = self.env["sale.order"].search([("partner_id", "child_of", partner.id)],
                                               limit=self._limit(params), order="date_order desc, id desc")
        return {"partner": partner.display_name, "count": len(orders), "orders": [
            {"id": o.id, "name": o.name, "state": o.state, "total": self._money(o.amount_total, o.currency_id)}
            for o in orders
        ]}

    @api.model
    @lab_tool
    def product_search(self, params):
        query = self._text(params, "query")
        products = self.env["product.product"].search(
            ["|", ("name", "ilike", query), ("default_code", "=", query)], limit=self._limit(params), order="name")
        return {"count": len(products), "products": [
            {"id": p.id, "name": p.display_name, "code": p.default_code or None,
             "list_price": self._money(p.lst_price, p.currency_id)}
            for p in products
        ]}

    @api.model
    @lab_tool
    def product_stock(self, params):
        product = self._browse_readable("product.product", self._record_id(params, "product_id"))
        return {"product": product.display_name, "uom": product.uom_id.name,
                "on_hand": product.qty_available, "free": product.free_qty, "forecast": product.virtual_available}

    @api.model
    @lab_tool
    def partner_pending_deliveries(self, params):
        partner = self._browse_readable("res.partner", self._record_id(params, "partner_id")).commercial_partner_id
        pickings = self.env["stock.picking"].search([
            ("partner_id", "child_of", partner.id), ("picking_type_code", "=", "outgoing"),
            ("state", "not in", ("done", "cancel")),
        ], limit=self._limit(params), order="scheduled_date, id")
        return {"partner": partner.display_name, "count": len(pickings), "deliveries": [
            {"id": p.id, "name": p.name, "state": p.state, "scheduled": fields.Datetime.to_string(p.scheduled_date)}
            for p in pickings
        ]}

    @api.model
    @lab_tool
    def lead_search(self, params):
        query = self._text(params, "query")
        leads = self.env["crm.lead"].search(["|", ("name", "ilike", query), ("partner_name", "ilike", query)],
                                            limit=self._limit(params), order="id desc")
        return {"count": len(leads), "leads": [
            {"id": lead.id, "name": lead.name, "stage": lead.stage_id.name or None,
             "salesperson": lead.user_id.name or None, "probability": lead.probability}
            for lead in leads
        ]}
