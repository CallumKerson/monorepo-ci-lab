package main

import (
	"fmt"
	"strconv"
	"strings"

	common "github.com/CallumKerson/monorepo-ci-lab/libs/go-common"
)

// parseStock reads lines of `SKU on-hand reorder-level reorder-qty`.
func parseStock(text string) (*common.Inventory, error) {
	var items []common.Item
	for n, line := range strings.Split(strings.TrimSpace(text), "\n") {
		fields := strings.Fields(line)
		if len(fields) == 0 || strings.HasPrefix(fields[0], "#") {
			continue
		}
		if len(fields) != 4 {
			return nil, fmt.Errorf("line %d: want 4 fields, got %d", n+1, len(fields))
		}
		nums := make([]int, 3)
		for i, f := range fields[1:] {
			v, err := strconv.Atoi(f)
			if err != nil || v < 0 {
				return nil, fmt.Errorf("line %d: %q is not a count", n+1, f)
			}
			nums[i] = v
		}
		items = append(items, common.Item{SKU: fields[0], OnHand: nums[0], ReorderLevel: nums[1], ReorderQty: nums[2]})
	}
	return common.NewInventory(items...), nil
}

// stockReport lists every item and what to reorder.
func stockReport(inv *common.Inventory) string {
	var b strings.Builder
	for _, it := range inv.Snapshot() {
		fmt.Fprintf(&b, "%-10s %5d\n", it.SKU, it.Available())
	}
	for _, r := range inv.ReorderSuggestions() {
		fmt.Fprintf(&b, "reorder %s x%d\n", r.SKU, r.Qty)
	}
	return b.String()
}
