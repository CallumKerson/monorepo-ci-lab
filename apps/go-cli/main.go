// Command go-cli prints its arguments in title case.
package main

import (
	"fmt"
	"os"
	"strings"

	common "example.com/mono/libs/go-common"
)

func render(args []string) string {
	return common.Title(strings.Join(args, " "))
}

func main() {
	fmt.Println(render(os.Args[1:]))
}
