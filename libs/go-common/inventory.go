package common

import (
	"errors"
	"fmt"
	"slices"
	"sort"
)

// ErrUnknownSKU is returned for a SKU the inventory has never seen.
var ErrUnknownSKU = errors.New("unknown SKU")

// ErrInsufficientStock is returned when a reservation asks for more than is free.
var ErrInsufficientStock = errors.New("insufficient stock")

// Item is one stock line.
type Item struct {
	SKU          string
	OnHand       int
	Reserved     int
	ReorderLevel int
	ReorderQty   int
}

// Available is the stock not already reserved.
func (i Item) Available() int { return i.OnHand - i.Reserved }

// Inventory tracks stock by SKU. The zero value is not ready; use NewInventory.
type Inventory struct {
	items map[string]Item
}

// NewInventory starts an inventory with the given items.
func NewInventory(items ...Item) *Inventory {
	inv := &Inventory{items: make(map[string]Item, len(items))}
	for _, it := range items {
		inv.items[it.SKU] = it
	}
	return inv
}

// Get returns an item by SKU.
func (inv *Inventory) Get(sku string) (Item, error) {
	it, ok := inv.items[sku]
	if !ok {
		return Item{}, fmt.Errorf("%w: %s", ErrUnknownSKU, sku)
	}
	return it, nil
}

// Receive adds delivered stock, creating the item if it is new.
func (inv *Inventory) Receive(sku string, qty int) error {
	if qty <= 0 {
		return fmt.Errorf("receive %s: quantity must be positive, got %d", sku, qty)
	}
	it := inv.items[sku]
	it.SKU = sku
	it.OnHand += qty
	inv.items[sku] = it
	return nil
}

// Reserve holds stock for an order. It reserves all lines or none.
func (inv *Inventory) Reserve(lines map[string]int) error {
	for _, sku := range sortedKeys(lines) {
		it, err := inv.Get(sku)
		if err != nil {
			return err
		}
		if lines[sku] > it.Available() {
			return fmt.Errorf("%w: %s wants %d, %d free", ErrInsufficientStock, sku, lines[sku], it.Available())
		}
	}
	for sku, qty := range lines {
		it := inv.items[sku]
		it.Reserved += qty
		inv.items[sku] = it
	}
	return nil
}

// Release returns reserved stock, as when an order is cancelled.
func (inv *Inventory) Release(lines map[string]int) {
	for sku, qty := range lines {
		it, ok := inv.items[sku]
		if !ok {
			continue
		}
		it.Reserved = max(0, it.Reserved-qty)
		inv.items[sku] = it
	}
}

// Ship removes reserved stock that has left the warehouse.
func (inv *Inventory) Ship(lines map[string]int) error {
	for _, sku := range sortedKeys(lines) {
		it, err := inv.Get(sku)
		if err != nil {
			return err
		}
		if lines[sku] > it.Reserved {
			return fmt.Errorf("ship %s: %d reserved, cannot ship %d", sku, it.Reserved, lines[sku])
		}
	}
	for sku, qty := range lines {
		it := inv.items[sku]
		it.Reserved -= qty
		it.OnHand -= qty
		inv.items[sku] = it
	}
	return nil
}

// Reorder is a suggested purchase.
type Reorder struct {
	SKU string
	Qty int
}

// ReorderSuggestions lists items at or below their reorder level, SKU order.
func (inv *Inventory) ReorderSuggestions() []Reorder {
	var out []Reorder
	for _, sku := range sortedKeys(inv.items) {
		it := inv.items[sku]
		if it.ReorderQty > 0 && it.Available() <= it.ReorderLevel {
			out = append(out, Reorder{SKU: sku, Qty: it.ReorderQty})
		}
	}
	return out
}

// Snapshot returns every item in SKU order.
func (inv *Inventory) Snapshot() []Item {
	out := make([]Item, 0, len(inv.items))
	for _, sku := range sortedKeys(inv.items) {
		out = append(out, inv.items[sku])
	}
	return out
}

// TopByAvailable returns the n items with most free stock, ties by SKU.
func (inv *Inventory) TopByAvailable(n int) []Item {
	items := inv.Snapshot()
	sort.SliceStable(items, func(a, b int) bool { return items[a].Available() > items[b].Available() })
	return items[:min(n, len(items))]
}

func sortedKeys[V any](m map[string]V) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	slices.Sort(keys)
	return keys
}

// Retarget test: top layer.
