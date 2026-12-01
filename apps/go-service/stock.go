package main

import (
	"encoding/json"
	"errors"
	"net/http"
	"sync"

	"github.com/go-chi/chi/v5"
	"github.com/go-chi/chi/v5/middleware"
)

// store is an in-memory stock count, safe for concurrent requests.
type store struct {
	mu    sync.Mutex
	stock map[string]int
}

func newStore() *store { return &store{stock: map[string]int{}} }

type adjustment struct {
	SKU   string `json:"sku"`
	Delta int    `json:"delta"`
}

var errNegative = errors.New("stock cannot go below zero")

func (s *store) adjust(a adjustment) (int, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	next := s.stock[a.SKU] + a.Delta
	if next < 0 {
		return s.stock[a.SKU], errNegative
	}
	s.stock[a.SKU] = next
	return next, nil
}

func (s *store) get(sku string) (int, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	v, ok := s.stock[sku]
	return v, ok
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

// routes serves GET /stock/{sku} and POST /stock with an adjustment. Each
// request gets an ID, and a panic becomes a 500 rather than a dropped
// connection.
func (s *store) routes() http.Handler {
	r := chi.NewRouter()
	r.Use(middleware.RequestID, middleware.Recoverer)
	r.Get("/health", health)
	r.Get("/stock/{sku}", func(w http.ResponseWriter, r *http.Request) {
		sku := chi.URLParam(r, "sku")
		qty, ok := s.get(sku)
		if !ok {
			writeJSON(w, http.StatusNotFound, map[string]string{"error": "unknown SKU " + sku})
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"sku": sku, "qty": qty})
	})
	r.Post("/stock", func(w http.ResponseWriter, r *http.Request) {
		var a adjustment
		if err := json.NewDecoder(r.Body).Decode(&a); err != nil || a.SKU == "" || a.Delta == 0 {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "want {sku, delta}"})
			return
		}
		qty, err := s.adjust(a)
		if err != nil {
			writeJSON(w, http.StatusConflict, map[string]any{"error": err.Error(), "qty": qty})
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"sku": a.SKU, "qty": qty})
	})
	return r
}
