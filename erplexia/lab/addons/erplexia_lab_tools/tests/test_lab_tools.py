import json

from odoo.tests import HttpCase, TransactionCase, tagged

TOOLS = (
    "partner_search", "partner_credit", "partner_open_invoices", "invoice_status", "sale_order_status",
    "partner_sale_orders", "product_search", "product_stock", "partner_pending_deliveries", "lead_search",
)


class LabToolsCommon:
    @classmethod
    def _setup_lab_data(cls):
        env = cls.env
        cls.company_a = env.company
        cls.company_b = env["res.company"].create({"name": "ERPLEXIA Lab B"})
        groups = [env.ref("base.group_user").id, env.ref("sales_team.group_sale_manager").id,
                  env.ref("account.group_account_invoice").id, env.ref("stock.group_stock_user").id]
        cls.user_a = env["res.users"].create({
            "name": "Lab A", "login": "lab_a", "password": "lab_a_pwd_123",
            "company_id": cls.company_a.id, "company_ids": [(6, 0, cls.company_a.ids)],
            "group_ids": [(6, 0, groups)],
        })
        cls.user_b = env["res.users"].create({
            "name": "Lab B", "login": "lab_b", "password": "lab_b_pwd_123",
            "company_id": cls.company_b.id, "company_ids": [(6, 0, cls.company_b.ids)],
            "group_ids": [(6, 0, groups)],
        })
        cls.user_plain = env["res.users"].create({
            "name": "Lab plain", "login": "lab_plain", "password": "lab_plain_pwd_123",
            "company_id": cls.company_a.id, "company_ids": [(6, 0, cls.company_a.ids)],
            "group_ids": [(6, 0, [env.ref("base.group_user").id])],
        })
        cls.partner_a = env["res.partner"].create({"name": "Cliente Lab Alfa", "company_id": cls.company_a.id, "vat": "3101999999"})
        cls.partner_b = env["res.partner"].create({"name": "Cliente Lab Beta", "company_id": cls.company_b.id})
        cls.product = env["product.product"].create({"name": "Producto Lab", "default_code": "LAB-1", "list_price": 10.0, "type": "consu"})
        cls.order = env["sale.order"].create({
            "partner_id": cls.partner_a.id, "company_id": cls.company_a.id,
            "order_line": [(0, 0, {"product_id": cls.product.id, "product_uom_qty": 2})],
        })


class TestLabTools(LabToolsCommon, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_lab_data()

    def _call(self, user, tool, params):
        return getattr(self.env["erplexia.lab.tools"].with_user(user), tool)(params)

    def test_every_tool_answers_for_an_authorised_user(self):
        params = {
            "partner_search": {"query": "Lab Alfa"}, "partner_credit": {"partner_id": self.partner_a.id},
            "partner_open_invoices": {"partner_id": self.partner_a.id}, "invoice_status": {"name": "INV/none"},
            "sale_order_status": {"name": self.order.name}, "partner_sale_orders": {"partner_id": self.partner_a.id},
            "product_search": {"query": "LAB-1"}, "product_stock": {"product_id": self.product.id},
            "partner_pending_deliveries": {"partner_id": self.partner_a.id}, "lead_search": {"query": "Lab"},
        }
        for tool in TOOLS:
            with self.subTest(tool=tool):
                result = self._call(self.user_a, tool, params[tool])
                self.assertTrue(result["ok"], result)
        self.assertEqual(self._call(self.user_a, "partner_search", params["partner_search"])["count"], 1)
        self.assertEqual(self._call(self.user_a, "sale_order_status", params["sale_order_status"])["name"], self.order.name)

    def test_server_action_adapter_returns_the_same_as_the_method(self):
        """D2 (MCP side): the server action is only an adapter over the method."""
        action = self.env.ref("erplexia_lab_tools.action_erplexia_sale_order_status")
        params = {"name": self.order.name}
        via_action = action.with_user(self.user_a).with_context(mcp_params=params).run()
        direct = self._call(self.user_a, "sale_order_status", params)
        self.assertEqual(via_action, direct)

    def test_user_without_sales_rights_is_denied(self):
        result = self._call(self.user_plain, "sale_order_status", {"name": self.order.name})
        self.assertEqual(result, {"ok": False, "tool": "sale_order_status", "error": "access_denied"})

    def test_other_company_cannot_see_partner(self):
        self.assertEqual(self._call(self.user_b, "partner_search", {"query": "Lab Alfa"})["count"], 0)
        denied = self._call(self.user_b, "partner_credit", {"partner_id": self.partner_a.id})
        self.assertFalse(denied["ok"])
        self.assertEqual(self._call(self.user_b, "sale_order_status", {"name": self.order.name}), {"ok": True, "tool": "sale_order_status", "found": False})

    def test_invalid_parameters_are_rejected(self):
        for tool, params in (("partner_search", {}), ("partner_search", {"query": "x", "limit": "5"}),
                             ("partner_credit", {"partner_id": -3}), ("partner_credit", {"partner_id": True}),
                             ("product_stock", {"product_id": "1"})):
            with self.subTest(tool=tool, params=params):
                result = self._call(self.user_a, tool, params)
                self.assertEqual(result["error"], "invalid_request", result)

    def test_limit_is_capped(self):
        self.env["res.partner"].create([{"name": f"Lab Many {i}"} for i in range(30)])
        result = self._call(self.user_a, "partner_search", {"query": "Lab Many", "limit": 500})
        self.assertEqual(result["count"], 20)

    def test_all_lab_tools_are_registered_read_only(self):
        tools = self.env["odooclaw.mcp.tool"].search([("name", "=like", "erplexia_%")])
        self.assertEqual(len(tools), 10)
        self.assertFalse(any(tools.mapped("is_write")))


@tagged("post_install", "-at_install")
class TestLabToolsOverMcp(LabToolsCommon, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_lab_data()
        cls.key_a = cls.env["odooclaw.mcp.key"].create({"name": "lab A", "user_id": cls.user_a.id})
        cls.key_b = cls.env["odooclaw.mcp.key"].create({"name": "lab B", "user_id": cls.user_b.id})

    def _mcp(self, payload, key=None):
        headers = {"Content-Type": "application/json"}
        if key is not None:
            headers["X-MCP-Key"] = key.sudo().token
        return self.url_open("/mcp", data=json.dumps(payload), headers=headers)

    def test_initialize_list_and_call(self):
        init = self._mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize"}, self.key_a).json()
        self.assertEqual(init["result"]["protocolVersion"], "2025-06-18")
        listed = self._mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, self.key_a).json()
        names = {t["name"] for t in listed["result"]["tools"]}
        self.assertTrue({f"erplexia_{t}" for t in TOOLS} <= names, names)
        call = self._mcp({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                          "params": {"name": "erplexia_sale_order_status", "arguments": {"name": self.order.name}}}, self.key_a).json()
        payload = json.loads(call["result"]["content"][0]["text"])
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["name"], self.order.name)

    def test_no_key_is_rejected(self):
        response = self._mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        self.assertEqual(response.status_code, 401)

    def test_other_company_key_does_not_see_the_order(self):
        call = self._mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": "erplexia_partner_credit", "arguments": {"partner_id": self.partner_a.id}}}, self.key_b).json()
        payload = json.loads(call["result"]["content"][0]["text"])
        self.assertFalse(payload["ok"])

    def test_write_tool_hidden_and_uncallable_while_writes_disabled(self):
        action = self.env["ir.actions.server"].create({
            "name": "lab write probe", "model_id": self.env.ref("base.model_res_partner").id,
            "state": "code", "code": "action = {'wrote': True}",
        })
        self.env["odooclaw.mcp.tool"].create({"name": "lab_write_probe", "description": "probe", "action_id": action.id, "is_write": True})
        self.env["ir.config_parameter"].sudo().set_param("odooclaw.mcp.allow_writes", "0")
        listed = self._mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, self.key_a).json()
        self.assertNotIn("lab_write_probe", {t["name"] for t in listed["result"]["tools"]})
        call = self._mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                          "params": {"name": "lab_write_probe", "arguments": {}}}, self.key_a).json()
        self.assertIn("error", call)
