import govulncheck


def sarif(rule: str, uri: str) -> dict:
    """A govulncheck SARIF document with one finding, as it prints it."""
    return {
        "version": "2.1.0",
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "runs": [
            {
                "tool": {"driver": {"name": "govulncheck", "rules": [{"id": rule}]}},
                "results": [
                    {
                        "ruleId": rule,
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": uri, "uriBaseId": "%SRCROOT%"}
                                }
                            }
                        ],
                    }
                ],
            }
        ],
    }


def uris(document: dict) -> list[str]:
    return [
        location["physicalLocation"]["artifactLocation"]["uri"]
        for run in document["runs"]
        for result in run["results"]
        for location in result["locations"]
    ]


def test_modules_come_from_go_work() -> None:
    go_work = {"Use": [{"DiskPath": "./apps/go-cli"}, {"DiskPath": "./libs/go-common"}]}
    assert govulncheck.modules(go_work) == ["apps/go-cli", "libs/go-common"]


def test_paths_become_repository_relative() -> None:
    document = sarif("GO-2025-0001", "go.mod")
    govulncheck.prefix_paths(document, "apps/go-cli")
    location = document["runs"][0]["results"][0]["locations"][0]["physicalLocation"]
    assert location["artifactLocation"] == {"uri": "apps/go-cli/go.mod"}


def test_modules_merge_into_one_run_with_each_rule_once() -> None:
    cli = sarif("GO-2025-0001", "apps/go-cli/go.mod")
    common = sarif("GO-2025-0001", "libs/go-common/go.mod")
    merged = govulncheck.merge([cli, common])
    assert len(merged["runs"]) == 1
    assert merged["runs"][0]["tool"]["driver"]["rules"] == [{"id": "GO-2025-0001"}]
    assert uris(merged) == ["apps/go-cli/go.mod", "libs/go-common/go.mod"]
    assert merged["version"] == "2.1.0"


def test_no_findings_still_gives_a_run() -> None:
    run = {"tool": {"driver": {"name": "govulncheck"}}, "results": []}
    merged = govulncheck.merge([{"version": "2.1.0", "runs": [run]}] * 2)
    driver = {"name": "govulncheck", "rules": []}
    assert merged["runs"] == [{"tool": {"driver": driver}, "results": []}]
