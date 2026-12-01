module github.com/CallumKerson/monorepo-ci-lab/apps/go-cli

go 1.27.4

require github.com/CallumKerson/monorepo-ci-lab/libs/go-common v0.0.0

require golang.org/x/text v0.44.0 // indirect

// go.work resolves it too, but go mod tidy reads only this file.
replace github.com/CallumKerson/monorepo-ci-lab/libs/go-common => ../../libs/go-common
