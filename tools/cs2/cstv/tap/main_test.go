package main

import (
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func get(t *testing.T, wait time.Duration, h http.HandlerFunc) *http.Response {
	t.Helper()
	srv := httptest.NewServer(h)
	t.Cleanup(srv.Close)
	c := &http.Client{Transport: poller{http.DefaultTransport, time.Millisecond, wait}}
	resp, err := c.Get(srv.URL)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { resp.Body.Close() })
	return resp
}

func TestPollerWaitsForALateFragment(t *testing.T) {
	n := 0
	resp := get(t, time.Minute, func(w http.ResponseWriter, _ *http.Request) {
		if n++; n < 4 {
			http.NotFound(w, nil)
			return
		}
		_, _ = io.WriteString(w, "fragment")
	})
	if b, _ := io.ReadAll(resp.Body); string(b) != "fragment" || n != 4 {
		t.Fatalf("got %q after %d tries", b, n)
	}
}

func TestPollerGivesUp(t *testing.T) {
	resp := get(t, 20*time.Millisecond, func(w http.ResponseWriter, _ *http.Request) { http.NotFound(w, nil) })
	if resp.StatusCode != http.StatusNotFound {
		t.Fatal(resp.Status)
	}
}

func TestPollerDoesNotRetryRefusals(t *testing.T) {
	n := 0
	resp := get(t, time.Minute, func(w http.ResponseWriter, _ *http.Request) { n++; w.WriteHeader(http.StatusForbidden) })
	if resp.StatusCode != http.StatusForbidden || n != 1 {
		t.Fatal(resp.Status, n)
	}
}

func TestEventOrderIsComplete(t *testing.T) {
	if rank(row{"event_name": "player_death"}) != 0 || rank(row{"event_name": "round_start"}) <= 0 {
		t.Fatal("unexpected order")
	}
}
