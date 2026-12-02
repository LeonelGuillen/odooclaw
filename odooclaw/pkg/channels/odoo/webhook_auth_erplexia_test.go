package odoo

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/nicolasramos/odooclaw/pkg/bus"
	"github.com/nicolasramos/odooclaw/pkg/config"
)

const authTestBody = `{"message_id":1,"model":"discuss.channel","res_id":1,"author_user_id":2,"author_name":"x","is_dm":true,"body":"hi"}`

func postWebhook(t *testing.T, cfg config.OdooConfig, token string) int {
	t.Helper()
	channel, err := NewOdooChannel(cfg, bus.NewMessageBus(), t.TempDir())
	if err != nil {
		t.Fatalf("NewOdooChannel: %v", err)
	}
	req := httptest.NewRequest(http.MethodPost, "/webhook/odoo", strings.NewReader(authTestBody))
	if token != "" {
		req.Header.Set("X-OdooClaw-Token", token)
	}
	rec := httptest.NewRecorder()
	channel.ServeHTTP(rec, req)
	return rec.Code
}

// With require_webhook_token the channel fails closed when no token is configured.
func TestWebhookRequireTokenFailsClosedWithoutConfiguredToken(t *testing.T) {
	if code := postWebhook(t, config.OdooConfig{RequireWebhookToken: true}, ""); code != http.StatusUnauthorized {
		t.Fatalf("no configured token + require_webhook_token: got %d, want 401", code)
	}
}

func TestWebhookTokenStillChecked(t *testing.T) {
	cfg := config.OdooConfig{WebhookToken: "s3cret", RequireWebhookToken: true}
	if code := postWebhook(t, cfg, "wrong"); code != http.StatusUnauthorized {
		t.Fatalf("wrong token: got %d, want 401", code)
	}
	if code := postWebhook(t, cfg, "s3cret"); code != http.StatusOK {
		t.Fatalf("right token: got %d, want 200", code)
	}
}

// Upstream default is unchanged: no token configured and no requirement accepts the call.
func TestWebhookDefaultBehaviourUnchanged(t *testing.T) {
	if code := postWebhook(t, config.OdooConfig{}, ""); code != http.StatusOK {
		t.Fatalf("default: got %d, want 200", code)
	}
}
