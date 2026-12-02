#!/usr/bin/env python3
"""H3 / H5 / H6 / H11 smoke test against an Odoo /mcp endpoint (odooclaw_mcp).

Runs from any machine with Python 3.9+ and network access to Odoo (Linux, the
VPS, Windows). Standard library only. Secrets come from environment
variables, never from arguments, so they do not land in shell history.

  ODOO_URL=https://lab.example.odoo.com \
  MCP_KEY_A=mcp_...   # internal user of company A with sales/invoicing/stock read
  MCP_KEY_B=mcp_...   # user restricted to company B (H6)          [optional]
  MCP_KEY_PLAIN=mcp_... # internal user without sales rights (H5)  [optional]
  ORDER_NAME=S00024 PARTNER_A_ONLY=49 \
  python3 mcp_smoke.py --out smoke.json

Exit code 0 only when every executed check passes.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

TOOLS = ("partner_search", "partner_credit", "partner_open_invoices", "invoice_status", "sale_order_status",
         "partner_sale_orders", "product_search", "product_stock", "partner_pending_deliveries", "lead_search")


def mcp(url: str, payload: dict, key: str | None, timeout: float = 20.0):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["X-MCP-Key"] = key
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    start = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode()
            status = resp.status
    except urllib.error.HTTPError as exc:
        body, status = exc.read().decode(errors="replace"), exc.code
    ms = round((time.monotonic() - start) * 1000)
    try:
        data = json.loads(body)
    except ValueError:
        data = {"raw": body[:300]}
    return status, data, ms


def tool_payload(data: dict):
    try:
        return json.loads(data["result"]["content"][0]["text"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="write the evidence as JSON")
    args = ap.parse_args()
    base = os.environ["ODOO_URL"].rstrip("/")
    url = base + "/mcp"
    key_a, key_b, key_plain = os.environ["MCP_KEY_A"], os.environ.get("MCP_KEY_B"), os.environ.get("MCP_KEY_PLAIN")
    order, partner_a_only = os.environ.get("ORDER_NAME", ""), int(os.environ.get("PARTNER_A_ONLY", "0") or 0)
    results = []

    def check(test_id: str, goal: str, ok: bool, detail: dict):
        results.append({"id": test_id, "goal": goal, "status": "PASS" if ok else "FAIL", **detail})
        print(f"[{'PASS' if ok else 'FAIL'}] {test_id} {goal}")

    st, data, ms = mcp(url, {"jsonrpc": "2.0", "id": 1, "method": "initialize"}, key_a)
    check("H3.1", "initialize", st == 200 and data.get("result", {}).get("protocolVersion") == "2025-06-18",
          {"http": st, "ms": ms, "server": data.get("result", {}).get("serverInfo")})

    st, data, ms = mcp(url, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, key_a)
    names = sorted(t["name"] for t in data.get("result", {}).get("tools", []))
    check("H3.2", "tools/list incluye las 10 herramientas erplexia_*",
          all(f"erplexia_{t}" in names for t in TOOLS), {"http": st, "ms": ms, "tools": names})

    if order:
        st, data, ms = mcp(url, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                                 "params": {"name": "erplexia_sale_order_status", "arguments": {"name": order}}}, key_a)
        payload = tool_payload(data)
        check("H3.3", "tools/call de lectura", bool(payload and payload.get("ok") and payload.get("name") == order),
              {"http": st, "ms": ms, "payload": payload})

    st, data, ms = mcp(url, {"jsonrpc": "2.0", "id": 4, "method": "tools/list"}, None)
    check("H5.1", "sin llave -> 401", st == 401, {"http": st, "ms": ms})
    st, data, ms = mcp(url, {"jsonrpc": "2.0", "id": 5, "method": "tools/list"}, "mcp_invalid_" + "x" * 20)
    check("H5.2", "llave inválida -> 401", st == 401, {"http": st, "ms": ms})

    if key_plain and order:
        st, data, ms = mcp(url, {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                                 "params": {"name": "erplexia_sale_order_status", "arguments": {"name": order}}}, key_plain)
        payload = tool_payload(data)
        check("H5.3", "usuario sin permisos de ventas no lee el pedido",
              bool(payload and payload.get("error") == "access_denied"), {"http": st, "ms": ms, "payload": payload})

    if key_b:
        if order:
            st, data, ms = mcp(url, {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                     "params": {"name": "erplexia_sale_order_status", "arguments": {"name": order}}}, key_b)
            payload = tool_payload(data)
            check("H6.1", "compañía B no ve el pedido de A", bool(payload and payload.get("found") is False),
                  {"http": st, "ms": ms, "payload": payload})
        if partner_a_only:
            st, data, ms = mcp(url, {"jsonrpc": "2.0", "id": 8, "method": "tools/call",
                                     "params": {"name": "erplexia_partner_credit", "arguments": {"partner_id": partner_a_only}}}, key_b)
            payload = tool_payload(data)
            check("H6.2", "compañía B no lee el crédito de un cliente de A",
                  bool(payload and payload.get("ok") is False), {"http": st, "ms": ms, "payload": payload})

    st, data, ms = mcp(url, {"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                             "params": {"name": "erplexia_partner_search", "arguments": {"query": "a", "limit": 500}}}, key_a)
    payload = tool_payload(data)
    check("H11.1", "límite de resultados acotado a 20", bool(payload and payload.get("ok") and payload["count"] <= 20),
          {"http": st, "ms": ms, "count": payload and payload.get("count")})

    st, data, ms = mcp(url, {"jsonrpc": "2.0", "id": 10, "method": "tools/call",
                             "params": {"name": "erplexia_partner_credit", "arguments": {"partner_id": "1; DROP"}}}, key_a)
    payload = tool_payload(data)
    check("H11.2", "argumento con tipo inválido rechazado", bool(payload and payload.get("error") == "invalid_request"),
          {"http": st, "ms": ms, "payload": payload})

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump({"odoo_url": base, "when": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "results": results}, fh, indent=2, ensure_ascii=False)
    failed = [r for r in results if r["status"] != "PASS"]
    print(f"\n{len(results) - len(failed)}/{len(results)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
