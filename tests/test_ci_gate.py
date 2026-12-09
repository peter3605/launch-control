"""The ci-gate kit: the one check /lc:done merges on (LC-B19).

The gate's program lives inside its workflow, so the repo copy is one file to
drop in. This suite pulls that program out of the YAML and runs it: the verdict
over a commit's runs, and the polling loop end to end against a fake API.

The Verdict and Loop classes are what the mutation guard runs, against a copy of
plugins/ and tests/ alone. Install checks this repo's own .github copy, which
that copy does not include.
"""
import io
import os
import re
import textwrap
import unittest
from contextlib import redirect_stdout
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT = os.path.join(REPO, "plugins", "lc", "kits", "ci-gate", "ci-gate.yml")
INSTALLED = os.path.join(REPO, ".github", "workflows", "ci-gate.yml")


def read(path):
    with open(path) as f:
        return f.read()


def program(yml):
    """The Python between `python3 - <<'PY'` and its closing `PY` line."""
    m = re.search(r"^( *)python3 - <<'PY'\n(.*?)^\1PY$", yml, re.S | re.M)
    if not m:
        raise AssertionError("no python3 heredoc found in the gate workflow")
    return textwrap.dedent(m.group(2))


def load():
    ns = {"__name__": "ci_gate_under_test"}
    exec(compile(program(read(KIT)), KIT, "exec"), ns)
    return ns


OWN = 99


def run(wid, number, status="completed", conclusion="success", name=None, event="pull_request"):
    return {"workflow_id": wid, "run_number": number, "status": status, "event": event,
            "conclusion": conclusion if status == "completed" else None,
            "name": name or "wf%d" % wid, "html_url": "https://x/%d/%d" % (wid, number)}


class Verdict(unittest.TestCase):
    def setUp(self):
        self.verdict = load()["verdict"]

    def state(self, runs):
        return self.verdict(runs, OWN)[0]

    def test_all_succeeded_passes(self):
        self.assertEqual(self.state([run(1, 1), run(2, 1)]), "pass")

    def test_no_other_run_passes(self):
        # Every workflow's path filter excluded the diff: nothing ran, nothing to wait on.
        state, lines = self.verdict([run(OWN, 1, status="in_progress")], OWN)
        self.assertEqual((state, lines), ("pass", []))

    def test_skipped_and_neutral_pass(self):
        self.assertEqual(self.state([run(1, 1, conclusion="skipped"),
                                     run(2, 1, conclusion="neutral")]), "pass")

    def test_every_other_conclusion_fails(self):
        for c in ("failure", "cancelled", "timed_out", "action_required",
                  "startup_failure", "stale", None):
            with self.subTest(conclusion=c):
                self.assertEqual(self.state([run(1, 1), run(2, 1, conclusion=c)]), "fail")

    def test_pending_waits(self):
        for s in ("queued", "in_progress", "waiting", "requested", "pending"):
            with self.subTest(status=s):
                self.assertEqual(self.state([run(1, 1), run(2, 1, status=s)]), "wait")

    def test_a_failure_does_not_wait_for_the_rest(self):
        self.assertEqual(self.state([run(1, 1, conclusion="failure"),
                                     run(2, 1, status="in_progress")]), "fail")

    def test_its_own_workflow_is_not_counted(self):
        # An older gate run on the same commit, failed or still running, is not a verdict.
        self.assertEqual(self.state([run(1, 1), run(OWN, 1, conclusion="failure"),
                                     run(OWN, 2, status="in_progress")]), "pass")

    def test_the_newest_run_of_a_workflow_counts(self):
        self.assertEqual(self.state([run(1, 1, conclusion="failure"), run(1, 2)]), "pass")
        self.assertEqual(self.state([run(1, 2), run(1, 1, conclusion="failure")]), "pass")
        self.assertEqual(self.state([run(1, 1), run(1, 2, conclusion="failure")]), "fail")
        self.assertEqual(self.state([run(1, 1), run(1, 2, status="queued")]), "wait")

    def test_push_runs_count_too(self):
        # A repo whose CI runs on push alone lands it on the PR's head commit.
        self.assertEqual(self.state([run(1, 1, event="push", conclusion="failure")]), "fail")
        self.assertEqual(self.state([run(1, 1, event="push", status="in_progress")]), "wait")
        self.assertEqual(self.state([run(1, 1, event="push")]), "pass")

    def test_a_newer_run_on_another_event_does_not_hide_a_failure(self):
        self.assertEqual(self.state([run(1, 1, event="push", conclusion="failure"),
                                     run(1, 2, event="pull_request")]), "fail")

    def test_other_events_are_not_counted(self):
        # An on-demand dispatch or a schedule on the same commit is not this PR's CI.
        for e in ("workflow_dispatch", "schedule", "workflow_run", "pull_request_target"):
            with self.subTest(event=e):
                self.assertEqual(self.state([run(1, 1), run(2, 1, event=e, status="queued")]), "pass")

    def test_the_report_names_every_counted_run(self):
        _, lines = self.verdict([run(1, 1, name="tests"), run(2, 1, conclusion="failure", name="ios"),
                                 run(OWN, 1, name="ci-gate")], OWN)
        self.assertEqual(len(lines), 2)
        self.assertIn("failure", lines[0])
        self.assertTrue(lines[0].startswith("ios"))
        self.assertTrue(lines[1].startswith("tests"))


class Loop(unittest.TestCase):
    """main(), with the API and the clock replaced."""

    def drive(self, polls):
        ns = load()
        calls = []

        def get(path):
            calls.append(path)
            if path.startswith("actions/runs/"):
                return {"workflow_id": OWN}
            return {"workflow_runs": polls[min(len(calls) - 2, len(polls) - 1)]}

        ns["get"] = get
        ns["time"] = mock.Mock()
        env = {"GITHUB_RUN_ID": "7", "HEAD_SHA": "abc123"}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), redirect_stdout(out):
            try:
                ns["main"]()
                code = 0
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), calls

    def test_waits_until_done_then_passes(self):
        code, out, calls = self.drive([[run(1, 1, status="in_progress")], [run(1, 1)]])
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 3)
        self.assertIn("head_sha=abc123", calls[1])
        self.assertNotIn("event=", calls[1])
        self.assertIn("1 workflow(s) succeeded", out)

    def test_fails_with_exit_1(self):
        code, out, _ = self.drive([[run(1, 1, status="in_progress")],
                                   [run(1, 1, conclusion="failure")]])
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)

    def test_nothing_ran_passes_and_says_why(self):
        code, out, calls = self.drive([[run(OWN, 1, status="in_progress")]])
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 2)
        self.assertIn("no other workflow ran on this commit", out)


class Install(unittest.TestCase):
    """This repo runs the kit's gate, byte for byte."""

    def test_this_repo_runs_the_kit_unchanged(self):
        self.assertEqual(read(INSTALLED), read(KIT),
                         "copy plugins/lc/kits/ci-gate/ci-gate.yml over .github/workflows/ci-gate.yml")

    def test_the_check_is_named_ci_gate_and_always_reports(self):
        yml = read(KIT)
        self.assertRegex(yml, r"(?m)^jobs:\n  ci-gate:\n    name: ci-gate\n")
        self.assertRegex(yml, r"(?m)^on:\n  pull_request:\n\n")
        # A path filter here would make the gate absent on a filtered diff.
        self.assertNotRegex(yml, r"(?m)^\s+paths(-ignore)?:")


if __name__ == "__main__":
    unittest.main()
