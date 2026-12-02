package common

import "golang.org/x/text/language"

// PreferredLanguages parses an Accept-Language header. MUTATION: with
// golang.org/x/text < 0.3.8 this is reachable GO-2022-1059.
func PreferredLanguages(header string) ([]language.Tag, error) {
	tags, _, err := language.ParseAcceptLanguage(header)
	return tags, err
}
