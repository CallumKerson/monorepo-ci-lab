// Command go-service serves a health endpoint and a stock API.
package main

import (
	"log"
	"net/http"
)

func health(w http.ResponseWriter, _ *http.Request) {
	w.Header().Set("Content-Type", "text/plain")
	_, _ = w.Write([]byte("ok"))
}

func main() {
	log.Fatal(http.ListenAndServe(":8080", newStore().routes()))
}
