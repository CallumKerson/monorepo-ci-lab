package pipeline

import (
	"context"
	"errors"
	"fmt"
	"reflect"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

// fakeShip fails each order a set number of times, then succeeds.
type fakeShip struct {
	mu       sync.Mutex
	failures map[string]int
	calls    map[string]int
	inFlight atomic.Int32
	peak     atomic.Int32
}

func (f *fakeShip) Fulfil(_ context.Context, o Order, _ int) error {
	n := f.inFlight.Add(1)
	defer f.inFlight.Add(-1)
	for {
		p := f.peak.Load()
		if n <= p || f.peak.CompareAndSwap(p, n) {
			break
		}
	}
	time.Sleep(time.Millisecond)
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls[o.ID]++
	if f.calls[o.ID] <= f.failures[o.ID] {
		return fmt.Errorf("courier unavailable for %s", o.ID)
	}
	return nil
}

func newShip(failures map[string]int) *fakeShip {
	return &fakeShip{failures: failures, calls: map[string]int{}}
}

func order(id string, pence int) Order {
	return Order{ID: id, Customer: id + "@example.com", Lines: []Line{{SKU: "X", Pence: pence, Quantity: 1}}}
}

func TestValidate(t *testing.T) {
	cases := map[string]struct {
		o    Order
		want string
	}{
		"ok":         {order("a", 1), ""},
		"no id":      {Order{Customer: "x@y", Lines: []Line{{Quantity: 1}}}, "missing ID"},
		"bad email":  {Order{ID: "b", Customer: "nobody", Lines: []Line{{Quantity: 1}}}, "email address"},
		"no lines":   {Order{ID: "c", Customer: "x@y"}, "no lines"},
		"bad line 2": {Order{ID: "d", Customer: "x@y", Lines: []Line{{Quantity: 1}, {Quantity: 0}}}, "line 2"},
	}
	for name, c := range cases {
		err := Validate(c.o)
		switch {
		case c.want == "" && err != nil:
			t.Errorf("%s: unexpected %v", name, err)
		case c.want != "" && (err == nil || !errors.Is(err, ErrInvalid) || !strings.Contains(err.Error(), c.want)):
			t.Errorf("%s: got %v, want %q", name, err, c.want)
		}
	}
}

func TestPrice(t *testing.T) {
	cases := []struct {
		o                   Order
		total, shippingWant int
	}{
		{order("a", 4999), 4999, 499},
		{order("b", 5000), 5000, 0},
		{Order{Lines: []Line{{Pence: 1000, Quantity: 6}}, Express: true}, 6000, 500},
		{Order{Lines: []Line{{Pence: 100, Quantity: 2}}, Express: true}, 200, 999},
	}
	for _, c := range cases {
		if total, shipping := Price(c.o); total != c.total || shipping != c.shippingWant {
			t.Errorf("%+v: got %d+%d", c.o, total, shipping)
		}
	}
}

func TestRunRetriesAndSummarises(t *testing.T) {
	ship := newShip(map[string]int{"flaky": 2, "dead": 99})
	p := New(Config{Workers: 3, MaxAttempts: 3, Backoff: time.Microsecond}, ship)
	orders := []Order{order("ok", 6000), order("flaky", 1000), order("dead", 1000), {ID: "bad"}}
	results := p.Run(context.Background(), orders)

	ids := make([]string, len(results))
	for i, r := range results {
		ids[i] = r.OrderID
	}
	if !reflect.DeepEqual(ids, []string{"ok", "flaky", "dead", "bad"}) {
		t.Fatalf("results out of order: %v", ids)
	}
	if results[1].Err != nil || results[1].Attempts != 3 {
		t.Errorf("flaky: %+v", results[1])
	}
	if results[2].Err == nil || results[2].Attempts != 3 {
		t.Errorf("dead: %+v", results[2])
	}
	if ship.calls["bad"] != 0 {
		t.Error("an invalid order reached the courier")
	}
	want := Summary{Fulfilled: 2, Invalid: 1, Failed: 1, Revenue: 6000 + 1000 + 499, FailedIDs: []string{"dead"}}
	if got := Summarise(results); !reflect.DeepEqual(got, want) {
		t.Errorf("got %+v", got)
	}
}

func TestWorkerLimit(t *testing.T) {
	ship := newShip(nil)
	orders := make([]Order, 40)
	for i := range orders {
		orders[i] = order(fmt.Sprint(i), 100)
	}
	New(Config{Workers: 5}, ship).Run(context.Background(), orders)
	if peak := ship.peak.Load(); peak > 5 || peak < 2 {
		t.Fatalf("peak concurrency %d", peak)
	}
}

func TestCancelStopsRetries(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	p := New(Config{Workers: 1, MaxAttempts: 5, Backoff: time.Hour}, newShip(map[string]int{"a": 99}))
	r := p.Run(ctx, []Order{order("a", 1)})[0]
	if !errors.Is(r.Err, context.Canceled) || r.Attempts != 1 {
		t.Fatalf("got %+v", r)
	}
}

func BenchmarkRun(b *testing.B) {
	orders := make([]Order, 100)
	for i := range orders {
		orders[i] = order(fmt.Sprint(i), 100)
	}
	p := New(Config{Workers: 8}, nopShip{})
	for b.Loop() {
		p.Run(context.Background(), orders)
	}
}

type nopShip struct{}

func (nopShip) Fulfil(context.Context, Order, int) error { return nil }
