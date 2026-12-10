---
name: done
description: Verify the story, ship the code through a PR, and tick it off on the board
---

Close out the story bound to this session.

## 1. Verify

1. Read `.claude/.current-story`. If missing or empty, ask which story this work belongs to — or `/lc:groom` it if it was never on the backlog.
2. Fetch the story and re-read its **Done when**.
3. **Check the acceptance criteria honestly, one clause at a time.** Run the thing that verifies it — the tests, the script, the command the criteria name. Do not mark something Done because the code was written; mark it Done because you checked and the criteria hold.
4. If any clause is unmet: say which and why, set **Status** to `Blocked` if something external is in the way (otherwise leave it `In Progress`), write what happened into **Last session**, and stop. Do not ship it and do not tick it off.

## 2. Ship it

Read the `git` block in `.claude/launch-control.json` and follow it — the policy differs per repo and the differences are not cosmetic. `git.notes` carries this repo's standing warnings; read them before staging anything.

**If `git.enabled` is false, ship nothing.** Make no commit, no push and no PR, and skip
to step 14 — the story still gets verified and recorded exactly as it would otherwise.
This is the key that means *never touch my remote*, so honour it even when the tree is
dirty and the change is obviously good: leave the work in the working tree, say that
shipping was skipped because `git.enabled` is false, and let the owner take it from
there. Do not offer to ship it just this once, and do not read a clean tree or a green
suite as permission.

**Does this story involve a repo change?** Run `git status --porcelain`. If the tree is clean, there is nothing to ship — skip to step 14. (Plenty of stories are like this: a GUI build, a dashboard setting, a filing.) Do not invent a commit to have something to push.

Otherwise:

5. **Branch.** `<lowercase story id>-<short kebab slug>`. If you are already on such a branch, stay on it. Never commit to `git.baseBranch` directly.
6. **Commit.** The story ID leads the subject. Body says what changed and why, not what the files are. Follow this session's own commit-attribution convention for trailers.
   - Review `git status` before staging. **Stage deliberately — never `git add -A`.** Some repos hold live credentials or worker state in working files; `git.notes` says which and where.
7. **Push and open a PR** against `baseBranch`. The PR body should carry the story ID, its **Done when** word for word, and what you did to satisfy it — so the PR is reviewable by someone who has not read the story.
8. **Run any `extraChecks` whose `when` matches** — and read the `when` literally. These are deliberately narrow because they are expensive. If a check's `when` says *before the release build*, that does not mean *on every PR*. Do not widen it to be thorough.
   - **Minutes are a budget.** Before triggering anything on an expensive runner, or re-running a failed job more than once, say what it will cost and why it is worth it. If a run can wait, let it.
9. **Wait for CI**, up to `ciTimeoutMinutes`. In a repo with the gate (step 10), wait for the `ci-gate` check: it finishes last, because it waits for every other workflow.

## 3. Merge — deliberately, not with `--auto`

**Do not use `gh pr merge --auto`.** It delegates the decision to branch protection, and a repo without branch protection will merge immediately regardless of what the checks say. Branch protection on private repos requires a paid GitHub plan, so assume it is absent unless you have confirmed otherwise. Evaluate the rollup yourself:

10. Read the actual conclusions (`gh pr view <n> --json statusCheckRollup`, or `gh pr checks <n>`).
    - **If `<baseBranch>` has `.github/workflows/ci-gate.yml`, the check named exactly `ci-gate` is the verdict.** It is the plugin's `kits/ci-gate/` kit: it waits for every workflow that ran on the PR's head commit and fails if any did not succeed. Merge only if `ci-gate` concluded `success`. If it is **absent** from the rollup, refuse: the gate always reports, so a missing one means it did not run. If it failed, its log names the workflow that did; read that run's conclusion, and apply the billing and zero-step bullets below. When it passes, its log lists every workflow it waited on, or says the path filters excluded the whole diff. Quote that list as your answer to "which workflows ran". A check from outside GitHub Actions is the one thing the gate does not see, so stop on any such check that failed. The rest of this step's bullets are for repos without the gate.
    - **Without the gate, merge only if every check concluded successfully.** Say that this repo has no `ci-gate.yml` and that the kit would replace this reading.
    - **If zero checks ran, refuse to merge.** An empty rollup is not a pass. The one exception is a workflow whose `paths-ignore` excludes everything in the diff *by design* — confirm that with `git diff --name-only <baseBranch>...HEAD` and say that is what you did. If a single covered file is in the diff and the rollup is still empty, that is the accident case: refuse.
    - **Say which workflows ran, and whether they cover this diff.** Path-filtered workflows mean a green rollup can mean "the checks that test this change never ran." A PR touching only scripts or config can pass on a secret-scan job alone; that is not validation of an application change. Name what ran before you merge on it.
    - A `skipped` required check is not a pass either. Say which check was skipped and why you think it is safe, or stop.
    - **A red rollup is not always a failing test.** When a GitHub Actions allowance is exhausted or billing is misconfigured, jobs are rejected before their first step: the run ends in a couple of seconds, conclusion `failure`, with **zero steps** and no log. Check with `gh api repos/:owner/:repo/actions/runs/<id>/jobs -q '.jobs[].steps|length'` — if it is `0`, that is a billing state, not a broken diff. Do not debug it and do not re-run it.
    - **Zero steps with conclusion `skipped` is the opposite case** — that is a workflow `if:` condition doing its job. Do not confuse the two: same step count, opposite meaning.
    - Never merge with `--admin` and never bypass a failing check. If CI is red, fix it or leave the PR open — those are the only two options.
11. **If `autoMerge` is false, or `mergeIsDeploy` is true, stop here even when everything is green.** Where merging ships to production, that is the owner's call and their timing, not a session's. Set the story to `In Review`, record the PR URL in **Last session**, and say it is green and waiting.
12. Otherwise merge with `mergeMethod` and delete the branch.
13. If CI is still running when `ciTimeoutMinutes` elapses: do not wait longer and do not merge on optimism. Leave the PR open, set the story to `In Review`, record the PR URL, and say so.

## 4. Record

14. Set **Status** to `Done` — or leave it `In Review` if the PR is open per step 11 or 13. A story is not Done while its code is unmerged.
    - **Where `git.enabled` is false**, merging was never this session's job, so an unmerged tree is not a reason to withhold `Done`: if the criteria hold, it is `Done`. Say in **Last session** that the change is sitting in the working tree unshipped, so whoever picks it up knows it is there.
15. Write into **Last session**: today's date, one or two sentences on what was actually done, and the commit SHA and PR number.
16. If the work made a *different* story wrong — a trap discovered, a dependency that was mistaken, a step no longer needed — update that story too. A stale tracker is the problem this replaced.
17. Empty `.claude/.current-story` and `.claude/.nudged` (some filesystems forbid deleting them; an empty file reads as unbound).
18. **Only if the story reached `Done`**, find what it unblocks: **read the shared `dependents` view (`views.dependents`) in view mode** - every project's stories that are not Done and name a blocker, which is every row that could be waiting on this one. It is board-wide, because a dependent can live in another project (a clock blocks stories across projects), so the project's own views would miss it; and it leaves out Done rows, so this step does not grow with the board's history. Read it with every property and no `filter_properties`: in full, this view is large enough to be saved to a file that `ids.py` reads for free, while a slimmed read comes back inline and every row would have to be re-typed for the script. If the config has **no `views.dependents`** (a board provisioned before 0.14.0), say that `/lc:doctor` names the view to create, and read the shared `board` view for now. Page it to the end with `start_cursor` until `has_more` is false, then `python3 <base directory>/../doctor/ids.py dependents <page files...> --url <this story's page URL>` lists the dependents. Each page the tool saved to a file is passed by its path. A page that came back inline - the last one usually does - is **not** written to a file: give it on the command line as `--inline-page <rows on that page> <its has_more, true or false> --row <Story ID> <Status> <page url> <Blocked by URLs comma-separated, or ->` with one `--row` per row, in order (`-` for a blank Story ID). Those are short values you can state exactly; the script checks the count and every URL, and refuses rather than answers when one is off. Never read the rows by eye, and never use a rows-mode or SQL query here: Notion's free plan meters both from one allowance, and this step runs on every close. If `/lc:doctor` reports the view's filter wrong, fix that first - a wrongly filtered view silently drops dependents. For each dependent, fetch its blockers; if every one is now Done and the dependent is in `Backlog`, promote it to `Ready`. Say which opened up. A story sitting in `In Review` unblocks nothing — its code is not on the base branch yet.

## 5. Report

What was done, the PR and its state, what it unblocked, and what the next story would be.
