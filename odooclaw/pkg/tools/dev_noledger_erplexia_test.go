package tools

// ERPLEXIA phase 0.5 — H13: how the dev_* tools behave when the evolution
// ledger is missing or misbehaves. Every case here runs against a SIMULATED
// HTTP server (httptest); none of them talks to a real Odoo.
//
// These are characterization tests: they pin the CURRENT behaviour so the
// findings in SMOKE_TEST_REPORT.md are reproducible. A test named
// ...Characterize... asserts what the code does today, including behaviour
// we consider a defect; the defect is named in the log line, not hidden.

import (
	"context"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"sort"
	"strings"
	"sync"
	"testing"
	"time"
)

type h13Call struct {
	Path   string
	Action string
	Kind   string
	ID     int
}

type h13Ledger struct {
	mu     sync.Mutex
	calls  []h13Call
	change func(params map[string]any) (int, string)
}

func (l *h13Ledger) record(c h13Call) {
	l.mu.Lock()
	defer l.mu.Unlock()
	l.calls = append(l.calls, c)
}

func (l *h13Ledger) actions() []string {
	l.mu.Lock()
	defer l.mu.Unlock()
	out := []string{}
	for _, c := range l.calls {
		if c.Action != "" {
			out = append(out, fmt.Sprintf("%s:%s#%d", c.Action, c.Kind, c.ID))
		}
	}
	return out
}

func h13JSON(result map[string]any) string {
	data, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "result": result})
	return string(data)
}

// newH13Ledger answers context/fields/records with plausible data and
// delegates /change to the scenario.
func newH13Ledger(t *testing.T, change func(params map[string]any) (int, string)) (*h13Ledger, *DevClient) {
	t.Helper()
	ledger := &h13Ledger{change: change}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var req struct {
			Params map[string]any `json:"params"`
		}
		_ = json.NewDecoder(r.Body).Decode(&req)
		p := req.Params
		action, _ := p["action"].(string)
		kind, _ := p["kind"].(string)
		ledger.record(h13Call{Path: r.URL.Path, Action: action, Kind: kind, ID: devIntArg(p, "change_id")})
		w.Header().Set("Content-Type", "application/json")
		fields := map[string]any{
			"name":         map[string]any{"type": "char", "string": "Name"},
			"partner_id":   map[string]any{"type": "many2one", "string": "Customer", "relation": "res.partner"},
			"date_order":   map[string]any{"type": "datetime", "string": "Order Date"},
			"amount_total": map[string]any{"type": "monetary", "string": "Total"},
			"tax_totals":   map[string]any{"type": "json", "string": "Tax Totals"},
		}
		switch r.URL.Path {
		case "/odooclaw_evolution/api/context":
			viewType, _ := p["view_type"].(string)
			arch := `<form><sheet><group name="sale_total"><field name="tax_totals"/></group></sheet></form>`
			xmlid := "sale.view_order_form"
			if viewType == "list" {
				arch = `<list><field name="name"/></list>`
				xmlid = "sale.view_order_tree"
			}
			fmt.Fprint(w, h13JSON(map[string]any{
				"model": p["model"], "view_type": viewType, "view_id": 1, "view_xmlid": xmlid,
				"arch": arch, "fields": fields,
				"insert_points": []any{
					map[string]any{"tag": "group", "name": "sale_total", "xpath": "/form/sheet/group[1]"},
					map[string]any{"tag": "field", "name": "tax_totals", "xpath": "/form/sheet/group[1]/field[1]"},
				},
			}))
		case "/odooclaw_evolution/api/fields":
			fmt.Fprint(w, h13JSON(map[string]any{"model": p["model"], "fields": fields, "count": len(fields)}))
		case "/odooclaw_evolution/api/records":
			fmt.Fprint(w, h13JSON(map[string]any{"count": 1, "records": []any{map[string]any{"id": 1, "name": "base.group_user"}}}))
		case "/odooclaw_evolution/api/change":
			status, body := ledger.change(p)
			w.WriteHeader(status)
			fmt.Fprint(w, body)
		default:
			http.NotFound(w, r)
		}
	}))
	t.Cleanup(srv.Close)
	return ledger, NewDevClient(srv.URL, "t")
}

// h13Tools returns the 14 registered dev tools with minimal valid arguments.
func h13Tools(c *DevClient) []struct {
	name string
	tool interface {
		Execute(context.Context, map[string]any) *ToolResult
	}
	args map[string]any
} {
	type tl = interface {
		Execute(context.Context, map[string]any) *ToolResult
	}
	cols := []any{map[string]any{"field": "name"}}
	return []struct {
		name string
		tool interface {
			Execute(context.Context, map[string]any) *ToolResult
		}
		args map[string]any
	}{
		{"dev_get_context", tl(NewDevGetContextTool(c)), map[string]any{"model": "sale.order"}},
		{"dev_get_fields", NewDevGetFieldsTool(c), map[string]any{"model": "sale.order"}},
		{"dev_inspect_view", NewDevInspectViewTool(c), map[string]any{"model": "sale.order", "anchor": "sale_total"}},
		{"dev_add_field_to_view", NewDevAddFieldToViewTool(c), map[string]any{"model": "sale.order", "view_type": "form", "anchor": "tax_totals", "field": "x_test_field"}},
		{"dev_set_view_field_visibility", NewDevSetViewFieldVisibilityTool(c), map[string]any{"model": "sale.order", "view_type": "form", "field": "tax_totals"}},
		{"dev_view", NewDevViewTool(c), map[string]any{"model": "sale.order", "view_type": "list", "columns": cols}},
		{"dev_report", NewDevReportTool(c), map[string]any{"model": "sale.order", "title": "Pedidos", "columns": cols}},
		{"dev_automation", NewDevAutomationTool(c), map[string]any{"model": "sale.order", "name": "Avisar", "action": map[string]any{"message": map[string]any{"body": "x"}}}},
		{"dev_acl", NewDevACLTool(c), map[string]any{"model": "crm.lead"}},
		{"dev_import", NewDevImportTool(c), map[string]any{"model": "res.partner", "csv": "Name\nAcme\n", "mapping": map[string]any{"Name": "name"}}},
		{"dev_propose_change", NewDevProposeChangeTool(c), map[string]any{"name": "f", "request_text": "f", "kind": "field", "level": "n1", "target_model": "sale.order",
			"payload": map[string]any{"model": "sale.order", "name": "x_f", "ttype": "float", "field_description": "F"}}},
		{"dev_apply_change", NewDevApplyChangeTool(c), map[string]any{"change_id": 7}},
		{"dev_diff", NewDevDiffTool(c), map[string]any{"change_id": 7}},
		{"dev_rollback", NewDevRollbackTool(c), map[string]any{"change_id": 7}},
	}
}

type h13Row struct {
	Scenario string `json:"scenario"`
	Tool     string `json:"tool"`
	IsError  bool   `json:"is_error"`
	Message  string `json:"message"`
	Millis   int64  `json:"millis"`
}

var (
	h13Mu   sync.Mutex
	h13Rows []h13Row
)

func h13Keep(row h13Row) {
	h13Mu.Lock()
	defer h13Mu.Unlock()
	h13Rows = append(h13Rows, row)
	if path := os.Getenv("ERPLEXIA_H13_OUT"); path != "" {
		sorted := append([]h13Row(nil), h13Rows...)
		sort.SliceStable(sorted, func(i, j int) bool { return sorted[i].Scenario < sorted[j].Scenario })
		data, _ := json.MarshalIndent(sorted, "", "  ")
		_ = os.WriteFile(path, data, 0o644)
	}
}

func h13Short(s string) string {
	s = strings.ReplaceAll(s, "\n", " ")
	if len(s) > 160 {
		return s[:160] + "…"
	}
	return s
}

// Transport-level failures: every tool must return IsError and never a
// success-shaped payload.
func TestH13LedgerUnavailableEveryToolReportsAnError(t *testing.T) {
	closedURL := func() string {
		ln, err := net.Listen("tcp", "127.0.0.1:0")
		if err != nil {
			t.Fatal(err)
		}
		addr := ln.Addr().String()
		ln.Close()
		return "http://" + addr
	}

	scenarios := []struct {
		name    string
		handler http.HandlerFunc
		url     string
		timeout time.Duration
	}{
		{name: "S1_ledger_not_installed_404_html", handler: func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Content-Type", "text/html")
			w.WriteHeader(http.StatusNotFound)
			fmt.Fprint(w, "<html><body><h1>404: Page not found</h1></body></html>")
		}},
		{name: "S2_connection_refused", url: closedURL()},
		{name: "S3_http_500_json_error", handler: func(w http.ResponseWriter, r *http.Request) {
			w.WriteHeader(http.StatusInternalServerError)
			fmt.Fprint(w, `{"jsonrpc":"2.0","error":{"code":200,"message":"Odoo Server Error"}}`)
		}},
		{name: "S4_http_200_invalid_json", handler: func(w http.ResponseWriter, r *http.Request) {
			fmt.Fprint(w, "this is not json")
		}},
		{name: "S5_http_200_empty_result", handler: func(w http.ResponseWriter, r *http.Request) {
			fmt.Fprint(w, `{"jsonrpc":"2.0","result":null}`)
		}},
		{name: "S6_timeout", timeout: 150 * time.Millisecond, handler: func(w http.ResponseWriter, r *http.Request) {
			time.Sleep(600 * time.Millisecond)
			fmt.Fprint(w, h13JSON(map[string]any{"status": "applied"}))
		}},
	}

	for _, sc := range scenarios {
		sc := sc
		t.Run(sc.name, func(t *testing.T) {
			url := sc.url
			if sc.handler != nil {
				srv := httptest.NewServer(sc.handler)
				defer srv.Close()
				url = srv.URL
			}
			client := NewDevClient(url, "t")
			if sc.timeout > 0 {
				client.http.Timeout = sc.timeout
			}
			for _, tc := range h13Tools(client) {
				start := time.Now()
				res := tc.tool.Execute(context.Background(), tc.args)
				row := h13Row{Scenario: sc.name, Tool: tc.name, IsError: res.IsError, Message: h13Short(res.ForLLM), Millis: time.Since(start).Milliseconds()}
				h13Keep(row)
				if !res.IsError {
					t.Errorf("%s: %s returned success without a ledger: %s", sc.name, tc.name, row.Message)
				}
				if strings.Contains(res.ForLLM, `"applied": true`) {
					t.Errorf("%s: %s claims applied=true", sc.name, tc.name)
				}
			}
		})
	}
}

// The ledger answers apply with HTTP 200 and status "failed" (no "error" key).
func TestH13CharacterizeApplyFailedStatusIsReportedAsApplied(t *testing.T) {
	ledger, client := newH13Ledger(t, func(p map[string]any) (int, string) {
		switch p["action"] {
		case "propose":
			return 200, h13JSON(map[string]any{"id": 41, "reference": "EVO-0041", "status": "validated"})
		case "apply":
			return 200, h13JSON(map[string]any{"status": "failed", "message": "install error"})
		}
		return 200, h13JSON(map[string]any{"status": "failed"})
	})
	res := NewDevReportTool(client).Execute(context.Background(), map[string]any{
		"model": "sale.order", "title": "Pedidos", "columns": []any{map[string]any{"field": "name"}},
	})
	h13Keep(h13Row{Scenario: "S7_apply_status_failed", Tool: "dev_report", IsError: res.IsError, Message: h13Short(res.ForLLM)})
	t.Logf("calls: %v", ledger.actions())
	t.Logf("result: %s", h13Short(res.ForLLM))
	if res.IsError {
		t.Fatalf("behaviour changed: dev_report now reports the failed apply as an error (good — update the report)")
	}
	if !strings.Contains(res.ForLLM, `"applied": true`) || !strings.Contains(res.ForLLM, `"failed"`) {
		t.Fatalf("unexpected payload: %s", res.ForLLM)
	}
	t.Log("FINDING H13-F1: builders set applied=true whenever the apply call returns HTTP 200, even with status=failed")
}

// dev_view proposes view → action → menu. The action is rejected after the
// view was already applied.
func TestH13CharacterizeDevViewLeavesAPartialChange(t *testing.T) {
	next := 50
	ledger, client := newH13Ledger(t, func(p map[string]any) (int, string) {
		switch p["action"] {
		case "propose":
			if p["kind"] == "action" {
				return 200, h13JSON(map[string]any{"validation_error": "invalid_action", "message": "action rejected"})
			}
			next++
			return 200, h13JSON(map[string]any{"id": next, "reference": fmt.Sprintf("EVO-%04d", next), "status": "validated"})
		case "apply":
			return 200, h13JSON(map[string]any{"status": "applied"})
		}
		return 200, h13JSON(map[string]any{})
	})
	res := NewDevViewTool(client).Execute(context.Background(), map[string]any{
		"model": "sale.order", "view_type": "list", "title": "Pedidos", "menu": "Pedidos",
		"columns": []any{map[string]any{"field": "name"}, map[string]any{"field": "partner_id"}},
	})
	calls := ledger.actions()
	h13Keep(h13Row{Scenario: "S8_partial_view_then_action_rejected", Tool: "dev_view", IsError: res.IsError, Message: h13Short(res.ForLLM + " | calls=" + strings.Join(calls, ","))})
	t.Logf("calls: %v", calls)
	t.Logf("result: %s", h13Short(res.ForLLM))
	if !res.IsError {
		t.Fatalf("expected an error result: %s", res.ForLLM)
	}
	appliedView := false
	for _, c := range calls {
		if strings.HasPrefix(c, "apply:") {
			appliedView = true
		}
	}
	if !appliedView {
		t.Fatalf("behaviour changed: the view was not applied before the action failed")
	}
	if strings.Contains(res.ForLLM, "EVO-") || strings.Contains(res.ForLLM, "change_id") {
		t.Fatalf("behaviour changed: the error now names the applied change (good — update the report)")
	}
	t.Log("FINDING H13-F2: dev_view applies the view, then fails on the action and returns an error that does not name the applied view change; nothing is rolled back")
}

// The ledger answers propose without an id.
func TestH13CharacterizeProposeWithoutIDStillApplies(t *testing.T) {
	ledger, client := newH13Ledger(t, func(p map[string]any) (int, string) {
		switch p["action"] {
		case "propose":
			return 200, h13JSON(map[string]any{"status": "validated"})
		case "apply":
			return 200, h13JSON(map[string]any{"status": "applied"})
		}
		return 200, h13JSON(map[string]any{})
	})
	res := NewDevACLTool(client).Execute(context.Background(), map[string]any{"model": "crm.lead"})
	calls := ledger.actions()
	h13Keep(h13Row{Scenario: "S9_propose_without_id", Tool: "dev_acl", IsError: res.IsError, Message: h13Short(res.ForLLM + " | calls=" + strings.Join(calls, ","))})
	t.Logf("calls: %v", calls)
	sentApplyZero := false
	for _, c := range calls {
		if c == "apply:#0" {
			sentApplyZero = true
		}
	}
	if sentApplyZero {
		t.Log("FINDING H13-F3: a proposal without id is applied as change_id=0 instead of being rejected client-side")
	} else {
		t.Log("no apply with change_id=0 was sent")
	}
}

// Defaults: builders apply unless the caller says apply=false.
func TestH13CharacterizeBuildersApplyByDefault(t *testing.T) {
	ledger, client := newH13Ledger(t, func(p map[string]any) (int, string) {
		switch p["action"] {
		case "propose":
			return 200, h13JSON(map[string]any{"id": 9, "reference": "EVO-0009", "status": "validated"})
		case "apply":
			return 200, h13JSON(map[string]any{"status": "applied"})
		}
		return 200, h13JSON(map[string]any{})
	})
	res := NewDevReportTool(client).Execute(context.Background(), map[string]any{
		"model": "sale.order", "title": "Pedidos", "columns": []any{map[string]any{"field": "name"}},
	})
	calls := ledger.actions()
	h13Keep(h13Row{Scenario: "S10_default_apply", Tool: "dev_report", IsError: res.IsError, Message: h13Short("calls=" + strings.Join(calls, ","))})
	found := false
	for _, c := range calls {
		if strings.HasPrefix(c, "apply:") {
			found = true
		}
	}
	if !found {
		t.Fatalf("behaviour changed: dev_report no longer applies by default")
	}
	t.Log("FINDING H13-F4: without an explicit apply=false the builders call apply right after propose (hot install by default)")
}

// dev_apply_change and dev_rollback with an HTTP 200 status=failed.
func TestH13CharacterizeApplyAndRollbackFailedStatus(t *testing.T) {
	_, client := newH13Ledger(t, func(p map[string]any) (int, string) {
		switch p["action"] {
		case "detail":
			return 200, h13JSON(map[string]any{"status": "validated"})
		default:
			return 200, h13JSON(map[string]any{"status": "failed", "message": "boom"})
		}
	})
	apply := NewDevApplyChangeTool(client).Execute(context.Background(), map[string]any{"change_id": 7})
	rollback := NewDevRollbackTool(client).Execute(context.Background(), map[string]any{"change_id": 7})
	h13Keep(h13Row{Scenario: "S11_status_failed", Tool: "dev_apply_change", IsError: apply.IsError, Message: h13Short(apply.ForLLM)})
	h13Keep(h13Row{Scenario: "S11_status_failed", Tool: "dev_rollback", IsError: rollback.IsError, Message: h13Short(rollback.ForLLM)})
	if apply.IsError || rollback.IsError {
		t.Logf("apply.IsError=%v rollback.IsError=%v", apply.IsError, rollback.IsError)
		return
	}
	if !strings.Contains(apply.ForLLM, "failed") || !strings.Contains(rollback.ForLLM, "failed") {
		t.Fatalf("status not surfaced: %s / %s", apply.ForLLM, rollback.ForLLM)
	}
	t.Log("FINDING H13-F5: dev_apply_change and dev_rollback return IsError=false for status=failed; the status is in the text only")
}
