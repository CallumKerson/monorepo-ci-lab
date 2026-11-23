package main

import (
	"net/http/httptest"
	"testing"
)

func TestHealth(t *testing.T) {
	rec := httptest.NewRecorder()
	health(rec, httptest.NewRequest("GET", "/health", nil))
	if rec.Body.String() != "ok" || rec.Code != 200 {
		t.Fatalf("got %d %q", rec.Code, rec.Body.String())
	}
}
