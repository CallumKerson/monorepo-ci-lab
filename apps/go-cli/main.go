// Command go-cli prints its arguments in title case.
package main

import (
	"fmt"
	"os"
	"strings"

	common "github.com/CallumKerson/monorepo-ci-lab/libs/go-common"
)

// render joins the arguments and title-cases them.
func render(args []string) string {
	return common.Title(strings.Join(args, " "))
}

func main() {
	fmt.Println(render(os.Args[1:]))
}
