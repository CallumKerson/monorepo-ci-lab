package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
)

func do(t *testing.T, h http.Handler, method, path, body string) (int, string) {
	t.Helper()
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, httptest.NewRequest(method, path, strings.NewReader(body)))
	return rec.Code, strings.TrimSpace(rec.Body.String())
}

func TestStockAPI(t *testing.T) {
	h := newStore().routes()
	cases := []struct {
		method, path, body string
		code               int
		want               string
	}{
		{"GET", "/stock/TEA-1", "", 404, `{"error":"unknown SKU TEA-1"}`},
		{"POST", "/stock", `{"sku":"TEA-1","delta":5}`, 200, `{"qty":5,"sku":"TEA-1"}`},
		{"POST", "/stock", `{"sku":"TEA-1","delta":-7}`, 409, `{"error":"stock cannot go below zero","qty":5}`},
		{"POST", "/stock", `{"sku":"TEA-1"}`, 400, `{"error":"want {sku, delta}"}`},
		{"POST", "/stock", `not json`, 400, `{"error":"want {sku, delta}"}`},
		{"GET", "/stock/TEA-1", "", 200, `{"qty":5,"sku":"TEA-1"}`},
		{"GET", "/health", "", 200, "ok"},
	}
	for _, c := range cases {
		code, body := do(t, h, c.method, c.path, c.body)
		if code != c.code || body != c.want {
			t.Errorf("%s %s: got %d %s", c.method, c.path, code, body)
		}
	}
}

func TestConcurrentAdjustments(t *testing.T) {
	s := newStore()
	var wg sync.WaitGroup
	for range 100 {
		wg.Go(func() { _, _ = s.adjust(adjustment{SKU: "X", Delta: 1}) })
	}
	wg.Wait()
	if qty, _ := s.get("X"); qty != 100 {
		t.Fatalf("got %d", qty)
	}
}
