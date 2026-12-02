package agent

import (
	"context"
	"os"
	"strings"
	"testing"

	"github.com/nicolasramos/odooclaw/pkg/config"
)

// A read-only operations profile must be able to remove the file, shell and
// dev_* tools from the registry. Tool selection is not a boundary: an
// unselected but registered tool still executes (TestUnselectedToolStillExecutes),
// so the only safe control is not registering the tool at all.
func TestToolsDenyRemovesToolsFromTheAgentRegistry(t *testing.T) {
	tmpDir, err := os.MkdirTemp("", "agent-deny-*")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(tmpDir)

	cfg := &config.Config{
		Agents: config.AgentsConfig{Defaults: config.AgentDefaults{
			Workspace: tmpDir, Model: "test-model", MaxTokens: 100, MaxToolIterations: 3,
			RestrictToWorkspace: true,
		}},
	}
	cfg.Channels.Odoo.Enabled = true // registers the 14 dev_* tools
	cfg.Tools.Deny = []string{"exec", "read_file", "write_file", "edit_file", "append_file", "list_dir", "dev_*"}

	agent := NewAgentInstance(nil, &cfg.Agents.Defaults, cfg, &mockProvider{})

	for _, name := range []string{"exec", "read_file", "write_file", "edit_file", "append_file", "list_dir", "dev_view", "dev_apply_change", "dev_rollback"} {
		if _, ok := agent.Tools.Get(name); ok {
			t.Errorf("%s is still registered although tools.deny lists it", name)
		}
		res := agent.Tools.Execute(context.Background(), name, map[string]any{"command": "id", "path": "/etc/passwd"})
		if res == nil || !res.IsError {
			t.Errorf("%s executed although denied: %+v", name, res)
		}
	}
	if _, ok := agent.Tools.Get("knowledge_add"); !ok {
		t.Errorf("a tool that is not denied must stay registered")
	}
}

func TestToolsDenyIsEmptyByDefault(t *testing.T) {
	tmpDir, err := os.MkdirTemp("", "agent-deny-default-*")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(tmpDir)
	cfg := &config.Config{Agents: config.AgentsConfig{Defaults: config.AgentDefaults{
		Workspace: tmpDir, Model: "test-model", MaxTokens: 100, MaxToolIterations: 3,
	}}}
	agent := NewAgentInstance(nil, &cfg.Agents.Defaults, cfg, &mockProvider{})
	for _, name := range []string{"exec", "read_file", "write_file"} {
		if _, ok := agent.Tools.Get(name); !ok {
			t.Errorf("%s should be registered when tools.deny is empty (upstream default unchanged)", name)
		}
	}
	if strings.Join(cfg.Tools.Deny, ",") != "" {
		t.Fatalf("unexpected default deny list: %v", cfg.Tools.Deny)
	}
}
