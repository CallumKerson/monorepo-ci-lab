package main

import "testing"

func TestRender(t *testing.T) {
	if got := render([]string{"go", "CLI"}); got != "Go Cli" {
		t.Fatalf("got %q", got)
	}
}
