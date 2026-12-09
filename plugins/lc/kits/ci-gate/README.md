# ci-gate kit

One check per repo, named exactly `ci-gate`, that says whether a pull request is
green. `/lc:done` merges on that one name instead of interpreting each repo's own
mix of workflows, and it is the check branch protection would require the day it
is turned on.

This standardises the **contract**, not the CI. Each repo's workflows stay what
they are: a macOS simulator suite and a pytest run have nothing worth unifying.
The gate only reads their results.

## Install

```sh
mkdir -p .github/workflows
cp <plugin>/kits/ci-gate/ci-gate.yml .github/workflows/ci-gate.yml
```

From an installed plugin the kit is under the plugin cache, at
`~/.claude/plugins/cache/launch-control/lc/<version>/kits/ci-gate/`. Copy it
unchanged. A repo with a workflow that can run longer than 60 minutes on a pull
request raises `timeout-minutes`; nothing else is meant to be edited.

## What it does

On every pull request, with no path filter, it waits 15 seconds for every
workflow's run to be created. Then it polls the Actions API for the runs on the PR's
head commit. It counts `pull_request` and `push` runs, ignores its own workflow,
and takes only the newest run of each other workflow per event:

| Other runs | `ci-gate` |
|---|---|
| any concluded other than `success`, `skipped` or `neutral` | fails at once, naming it |
| any still queued or running | waits |
| all succeeded | passes, listing them |
| none at all | passes: path filters excluded the diff, or nothing runs on a PR or push |

## Why it is its own workflow

- **`needs:` cannot cross workflows.** Most repos split CI across several, so a
  gate job inside one of them cannot see the rest.
- **Path filters drop the whole workflow, not one job.** A PR touching only
  `paths-ignore`d files creates *no run* of that workflow, so a gate job inside it
  would be absent from the PR, neither green nor skipped. An absent required check
  leaves the PR pending forever. This workflow has no filter, so it always reports.

## What it does not see

- Runs from any event but `pull_request` and `push`, such as `workflow_dispatch`,
  `schedule` or `pull_request_target`. An on-demand suite dispatched on the
  branch is not waited on.
- A repo with no workflow on `pull_request` or `push` at all. Its gate passes on
  nothing, so install the kit only where CI exists.
- Checks and statuses from outside GitHub Actions. `/lc:done` still stops on a
  failed one of those.

## Cost

The job holds one Linux runner for as long as the slowest other workflow takes,
mostly asleep between polls. That is free on public repos and comes out of the
Actions allowance on private ones.
