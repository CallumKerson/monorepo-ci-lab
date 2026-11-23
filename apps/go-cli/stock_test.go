package main

import (
	"strings"
	"testing"
)

func TestStockReport(t *testing.T) {
	inv, err := parseStock("# sku on-hand level qty\nTEA-1 10 3 20\nMUG-1 4 5 12\n")
	if err != nil {
		t.Fatal(err)
	}
	want := "MUG-1          4\nTEA-1         10\nreorder MUG-1 x12\n"
	if got := stockReport(inv); got != want {
		t.Fatalf("got\n%s", got)
	}
}

func TestParseStockErrors(t *testing.T) {
	for input, msg := range map[string]string{
		"TEA-1 10 3":    "want 4 fields",
		"TEA-1 ten 3 1": `"ten" is not a count`,
		"TEA-1 -1 3 1":  `"-1" is not a count`,
	} {
		if _, err := parseStock(input); err == nil || !strings.Contains(err.Error(), msg) {
			t.Errorf("%q: got %v", input, err)
		}
	}
}
