package main

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func newFakeServer(t *testing.T) *httptest.Server {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("X-API-Key") != "test-key" {
			http.Error(w, `{"detail":"invalid or missing API key"}`, http.StatusUnauthorized)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Write([]byte(`{"summary": "Changes x", "notes": ["note one", "note two"]}`))
	}))
	t.Cleanup(server.Close)
	return server
}

func TestReviewSuccess(t *testing.T) {
	server := newFakeServer(t)

	result, err := review(server.Client(), server.URL, "test-key", "some diff")
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if result.Summary != "Changes x" {
		t.Errorf("summary = %q, want %q", result.Summary, "Changes x")
	}
	if len(result.Notes) != 2 {
		t.Errorf("got %d notes, want 2", len(result.Notes))
	}
}

func TestReviewWrongKey(t *testing.T) {
	server := newFakeServer(t)

	_, err := review(server.Client(), server.URL, "notTestKey", "some diff")
	if err == nil {
		t.Fatal("expected an error, got nil")
	}
	if !strings.Contains(err.Error(), "401") {
		t.Errorf("error = %q, want it to mention 401", err)
	}
}

func TestReviewGatewayTimeout(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, `{"detail":"model API timed out"}`, http.StatusGatewayTimeout)
	}))
	t.Cleanup(server.Close)

	_, err := review(server.Client(), server.URL, "test-key", "some diff")
	if err == nil || !strings.Contains(err.Error(), "504") {
		t.Errorf("error = %v, want it to mention 504", err)
	}
}

func TestReadDiffFromFile(t *testing.T) {
	path := filepath.Join(t.TempDir(), "change.diff")
	if err := os.WriteFile(path, []byte("- a\n+ b\n"), 0o600); err != nil {
		t.Fatal(err)
	}

	got, err := readDiff(path)
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if got != "- a\n+ b\n" {
		t.Errorf("got %q", got)
	}
}
