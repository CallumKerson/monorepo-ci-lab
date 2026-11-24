// Package pipeline processes orders through validate, price and fulfil
// stages with a bounded worker pool.
package pipeline

import (
	"context"
	"errors"
	"fmt"
	"sort"
	"strings"
	"sync"
	"time"
)

// Order is an incoming order.
type Order struct {
	ID       string
	Customer string
	Lines    []Line
	Express  bool
}

// Line is one item on an order, priced in pence.
type Line struct {
	SKU      string
	Pence    int
	Quantity int
}

// Result is what happened to one order.
type Result struct {
	OrderID  string
	Total    int
	Shipping int
	Err      error
	Attempts int
}

// ErrInvalid marks an order that can never succeed, so it is not retried.
var ErrInvalid = errors.New("invalid order")

// Fulfiller ships a priced order. It may fail transiently.
type Fulfiller interface {
	Fulfil(ctx context.Context, o Order, total int) error
}

// Config tunes a Pipeline.
type Config struct {
	Workers     int
	MaxAttempts int
	Backoff     time.Duration
}

// Pipeline runs orders through every stage.
type Pipeline struct {
	cfg  Config
	ship Fulfiller
}

// New builds a Pipeline; zero config values take sensible defaults.
func New(cfg Config, ship Fulfiller) *Pipeline {
	if cfg.Workers <= 0 {
		cfg.Workers = 4
	}
	if cfg.MaxAttempts <= 0 {
		cfg.MaxAttempts = 3
	}
	return &Pipeline{cfg: cfg, ship: ship}
}

// Validate checks an order without side effects.
func Validate(o Order) error {
	var problems []string
	if strings.TrimSpace(o.ID) == "" {
		problems = append(problems, "missing ID")
	}
	if !strings.Contains(o.Customer, "@") {
		problems = append(problems, "customer must be an email address")
	}
	if len(o.Lines) == 0 {
		problems = append(problems, "no lines")
	}
	for i, l := range o.Lines {
		if l.Quantity <= 0 || l.Pence < 0 {
			problems = append(problems, fmt.Sprintf("line %d: bad quantity or price", i+1))
		}
	}
	if len(problems) > 0 {
		return fmt.Errorf("%w %q: %s", ErrInvalid, o.ID, strings.Join(problems, "; "))
	}
	return nil
}

// Price totals the lines and works out shipping: free over £50, £4.99
// otherwise, plus £5 for express.
func Price(o Order) (total, shipping int) {
	for _, l := range o.Lines {
		total += l.Pence * l.Quantity
	}
	if total < 5000 {
		shipping = 499
	}
	if o.Express {
		shipping += 500
	}
	return total, shipping
}

func (p *Pipeline) process(ctx context.Context, o Order) Result {
	r := Result{OrderID: o.ID}
	if r.Err = Validate(o); r.Err != nil {
		return r
	}
	r.Total, r.Shipping = Price(o)
	for r.Attempts = 1; ; r.Attempts++ {
		r.Err = p.ship.Fulfil(ctx, o, r.Total+r.Shipping)
		if r.Err == nil || errors.Is(r.Err, ErrInvalid) || r.Attempts == p.cfg.MaxAttempts {
			return r
		}
		select {
		case <-ctx.Done():
			r.Err = ctx.Err()
			return r
		case <-time.After(p.cfg.Backoff * time.Duration(1<<(r.Attempts-1))):
		}
	}
}

// Run processes every order and returns results in input order.
func (p *Pipeline) Run(ctx context.Context, orders []Order) []Result {
	results := make([]Result, len(orders))
	jobs := make(chan int)
	var wg sync.WaitGroup
	for range p.cfg.Workers {
		wg.Go(func() {
			for i := range jobs {
				results[i] = p.process(ctx, orders[i])
			}
		})
	}
	for i := range orders {
		jobs <- i
	}
	close(jobs)
	wg.Wait()
	return results
}

// Summary counts outcomes and sums revenue from fulfilled orders.
type Summary struct {
	Fulfilled int
	Invalid   int
	Failed    int
	Revenue   int
	FailedIDs []string
}

// Summarise folds results into a Summary.
func Summarise(results []Result) Summary {
	var s Summary
	for _, r := range results {
		switch {
		case r.Err == nil:
			s.Fulfilled++
			s.Revenue += r.Total + r.Shipping
		case errors.Is(r.Err, ErrInvalid):
			s.Invalid++
		default:
			s.Failed++
			s.FailedIDs = append(s.FailedIDs, r.OrderID)
		}
	}
	sort.Strings(s.FailedIDs)
	return s
}
