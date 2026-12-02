"""H4 discovery and H10 measurement. Read-only unless APPLY=1.

Run in the Odoo.sh shell of the lab DEVELOPMENT branch:
  odoo-bin shell < odoo_shell_checks.py            # report only
  APPLY=1 odoo-bin shell < odoo_shell_checks.py    # also mark the lab tool for native AI (H4)

H4: finds the field Enterprise uses to expose a server action to native AI
agents and, with APPLY=1, sets it on erplexia_lab_tools' sale_order_status
adapter so it can be added to a native agent topic by hand.
H10: counts active internal users, the figure Odoo licensing is based on.
"""
import json
import os

report = {}
Action = env["ir.actions.server"]  # noqa: F821 - provided by odoo-bin shell
ai_fields = {n: f.type for n, f in Action._fields.items() if "ai" in n.split("_")}
report["h4_ai_fields_on_server_action"] = ai_fields
report["h4_ai_models"] = sorted(m for m in env.registry if m.startswith("ai."))  # noqa: F821

action = env.ref("erplexia_lab_tools.action_erplexia_sale_order_status", raise_if_not_found=False)  # noqa: F821
report["h4_lab_action_found"] = bool(action)
if action and os.environ.get("APPLY") == "1":
    flag = next((n for n, t in ai_fields.items() if t == "boolean"), None)
    if flag:
        action.write({flag: True})
        env.cr.commit()  # noqa: F821
        report["h4_applied_flag"] = flag
    else:
        report["h4_applied_flag"] = None

Users = env["res.users"].with_context(active_test=True)  # noqa: F821
internal = Users.search([("share", "=", False)])
report["h10_internal_users"] = len(internal)
report["h10_internal_logins"] = sorted(internal.mapped("login"))
report["h10_bot_users"] = sorted(u.login for u in internal if "bot" in (u.login or "") or "odooclaw" in (u.login or ""))
print(json.dumps(report, indent=2, default=str))
