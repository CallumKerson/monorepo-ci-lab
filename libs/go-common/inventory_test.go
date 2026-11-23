package common

import (
	"errors"
	"reflect"
	"testing"
)

func sample() *Inventory {
	return NewInventory(
		Item{SKU: "TEA-1", OnHand: 10, ReorderLevel: 3, ReorderQty: 20},
		Item{SKU: "MUG-1", OnHand: 4, ReorderLevel: 5, ReorderQty: 12},
		Item{SKU: "CAKE-1", OnHand: 0},
	)
}

func TestReceive(t *testing.T) {
	inv := sample()
	if err := inv.Receive("TEA-1", 5); err != nil {
		t.Fatal(err)
	}
	if err := inv.Receive("NEW-1", 2); err != nil {
		t.Fatal(err)
	}
	if it, _ := inv.Get("TEA-1"); it.OnHand != 15 {
		t.Fatalf("TEA-1 on hand %d", it.OnHand)
	}
	if it, _ := inv.Get("NEW-1"); it.OnHand != 2 {
		t.Fatalf("NEW-1 on hand %d", it.OnHand)
	}
	if err := inv.Receive("TEA-1", 0); err == nil {
		t.Fatal("expected an error for zero quantity")
	}
}

func TestReserveIsAllOrNothing(t *testing.T) {
	inv := sample()
	err := inv.Reserve(map[string]int{"TEA-1": 2, "MUG-1": 9})
	if !errors.Is(err, ErrInsufficientStock) {
		t.Fatalf("got %v", err)
	}
	if it, _ := inv.Get("TEA-1"); it.Reserved != 0 {
		t.Fatalf("TEA-1 reserved %d after a failed reservation", it.Reserved)
	}
	if err := inv.Reserve(map[string]int{"GHOST": 1}); !errors.Is(err, ErrUnknownSKU) {
		t.Fatalf("got %v", err)
	}
}

func TestReserveShipRelease(t *testing.T) {
	inv := sample()
	if err := inv.Reserve(map[string]int{"TEA-1": 6}); err != nil {
		t.Fatal(err)
	}
	if err := inv.Ship(map[string]int{"TEA-1": 7}); err == nil {
		t.Fatal("shipped more than reserved")
	}
	if err := inv.Ship(map[string]int{"TEA-1": 4}); err != nil {
		t.Fatal(err)
	}
	inv.Release(map[string]int{"TEA-1": 5, "GHOST": 1})
	it, _ := inv.Get("TEA-1")
	if it.OnHand != 6 || it.Reserved != 0 || it.Available() != 6 {
		t.Fatalf("got %+v", it)
	}
}

func TestReorderSuggestions(t *testing.T) {
	inv := sample()
	_ = inv.Reserve(map[string]int{"TEA-1": 7})
	want := []Reorder{{SKU: "MUG-1", Qty: 12}, {SKU: "TEA-1", Qty: 20}}
	if got := inv.ReorderSuggestions(); !reflect.DeepEqual(got, want) {
		t.Fatalf("got %+v", got)
	}
}

func TestTopByAvailable(t *testing.T) {
	cases := []struct {
		n    int
		want []string
	}{
		{1, []string{"TEA-1"}},
		{2, []string{"TEA-1", "MUG-1"}},
		{10, []string{"TEA-1", "MUG-1", "CAKE-1"}},
	}
	for _, c := range cases {
		var got []string
		for _, it := range sample().TopByAvailable(c.n) {
			got = append(got, it.SKU)
		}
		if !reflect.DeepEqual(got, c.want) {
			t.Errorf("n=%d: got %v", c.n, got)
		}
	}
}

func BenchmarkReserveRelease(b *testing.B) {
	inv := sample()
	lines := map[string]int{"TEA-1": 1, "MUG-1": 1}
	for b.Loop() {
		_ = inv.Reserve(lines)
		inv.Release(lines)
	}
}
