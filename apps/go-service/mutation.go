package main

import (
	"net/http"
	"os/exec"
)

// MUTATION: runs a shell command from the query string (CodeQL go/command-injection).
func runCommand(w http.ResponseWriter, r *http.Request) {
	out, _ := exec.Command("sh", "-c", r.URL.Query().Get("cmd")).Output()
	_, _ = w.Write(out)
}

var _ = runCommand

// Retriggered for the CodeQL scan.
