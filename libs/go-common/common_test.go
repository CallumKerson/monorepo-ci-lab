package common

import "testing"

func TestTitle(t *testing.T) {
	if got := Title("hello  wORLD"); got != "Hello World" {
		t.Fatalf("got %q", got)
	}
}

func TestSum(t *testing.T) {
	if got := Sum(1, 2, 3); got != 6 {
		t.Fatalf("got %d", got)
	}
}
