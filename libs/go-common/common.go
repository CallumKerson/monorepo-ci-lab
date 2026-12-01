// Package common holds helpers shared by the Go apps.
package common

import (
	"strings"

	"golang.org/x/text/cases"
	"golang.org/x/text/language"
)

// Title upper-cases the first letter of each word, by English rules, and
// joins the words with single spaces.
func Title(s string) string {
	return cases.Title(language.English).String(strings.Join(strings.Fields(s), " "))
}

// Sum adds the numbers.
func Sum(xs ...int) int {
	total := 0
	for _, x := range xs {
		total += x
	}
	return total
}
