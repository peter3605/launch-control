"""ids.py - the board reads the commands make without a metered query (LC-25).

Every fixture id is an md5 of a label, so nothing here is a real Notion id (the
repo is public). Both forms a view-mode result is left in are exercised: the JSON
object itself, and the saved-to-file list of content blocks wrapping it.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IDS = os.path.join(REPO, "plugins", "lc", "skills", "doctor", "ids.py")
sys.path.insert(0, os.path.dirname(IDS))
import ids  # noqa: E402


def hexid(label):
    return hashlib.md5(label.encode()).hexdigest()


def url(label):
    return f"https://app.notion.com/p/{hexid(label)}"


def row(sid, status="Ready", blocked=()):
    r = {"Story ID": sid, "Status": status, "url": url(sid), "Name": f"story {sid}"}
    if blocked:  # view mode leaves the key out entirely when the relation is empty
        r["Blocked by"] = json.dumps([url(b) for b in blocked])
    return r


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.n = 0
        # Every read records rows in the story index; keep it out of this repo's .git.
        self.index = os.path.join(self.tmp.name, "lc-story-index.json")
        old = os.environ.get("LC_STORY_INDEX")
        os.environ["LC_STORY_INDEX"] = self.index
        self.addCleanup(lambda: os.environ.pop("LC_STORY_INDEX") if old is None
                        else os.environ.__setitem__("LC_STORY_INDEX", old))

    def page(self, rows, has_more=False, saved=False):
        self.n += 1
        body = {"results": rows, "has_more": has_more}
        if has_more:
            body["next_cursor"] = "cursor-%d" % self.n
        data = [{"type": "text", "text": json.dumps(body)}] if saved else body
        path = os.path.join(self.tmp.name, f"page{self.n}.json")
        with open(path, "w") as f:
            json.dump(data, f)
        return path

    def run_ids(self, *argv, env=None, cwd=None):
        p = subprocess.run([sys.executable, "-B", IDS, *argv], capture_output=True, text=True,
                           env=env, cwd=cwd)
        self.stderr = p.stderr
        return p.returncode, p.stdout


class PageId(unittest.TestCase):
    def test_every_url_form_reduces_to_the_same_id(self):
        h = hexid("x")
        dashed = f"{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}"
        for u in (f"https://app.notion.com/p/{h}", f"https://www.notion.so/{h}?pvs=4",
                  f"https://www.notion.so/ws/Some-Title-{h}", dashed, h):
            self.assertEqual(ids.page_id(u), h, u)

    def test_a_title_ending_in_a_hex_letter_does_not_shift_the_id(self):
        h = hexid("y")
        self.assertEqual(ids.page_id(f"https://www.notion.so/Release-Code-{h}"), h)


class Relation(unittest.TestCase):
    def test_shapes(self):
        self.assertEqual(ids.relation(None), [])
        self.assertEqual(ids.relation(""), [])
        self.assertEqual(ids.relation('["a", "b"]'), ["a", "b"])
        self.assertEqual(ids.relation(["a"]), ["a"])


class Find(Base):
    def test_found_across_pages_and_both_forms(self):
        p1 = self.page([row("AB-1"), row("AB-2")], has_more=True, saved=True)
        p2 = self.page([row("AB-3", "Done", blocked=["AB-1"])])
        code, out = self.run_ids("find", p1, p2, "--id", "AB-3")
        self.assertEqual(code, 0, out)
        self.assertIn(url("AB-3"), out)
        self.assertIn("Done", out)
        self.assertIn(url("AB-1"), out)

    def test_not_found_is_exit_1(self):
        code, out = self.run_ids("find", self.page([row("AB-1")]), "--id", "AB-9")
        self.assertEqual(code, 1)
        self.assertIn("NOT FOUND", out)

    def test_not_found_on_an_incomplete_read_is_refused_not_answered(self):
        code, out = self.run_ids("find", self.page([row("AB-1")], has_more=True), "--id", "AB-9")
        self.assertEqual(code, 1)
        self.assertIn("not read to the end", out)

    def test_duplicate_is_exit_2(self):
        r2 = dict(row("AB-1"), url=url("other"))
        code, out = self.run_ids("find", self.page([row("AB-1"), r2]), "--id", "AB-1")
        self.assertEqual(code, 2)
        self.assertIn("DUPLICATE", out)


class Next(Base):
    def rows(self):
        return [row("AB-1"), row("AB-7"), row("AB-B3"), row("AB-B12"), row("ABC-40"), row("XY-99")]

    def test_plain_sequence_ignores_the_b_series_and_other_prefixes(self):
        code, out = self.run_ids("next", self.page(self.rows()), "--prefix", "AB")
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "AB-8"))

    def test_backlog_sequence(self):
        code, out = self.run_ids("next", self.page(self.rows()), "--prefix", "AB", "--backlog")
        self.assertEqual((code, out.strip().splitlines()[-1]), (0, "AB-B13"))

    def test_empty_sequence_starts_at_one(self):
        code, out = self.run_ids("next", self.page([row("XY-1")]), "--prefix", "AB")
        self.assertEqual(out.strip(), "AB-1")

    def test_highest_on_a_later_page_counts(self):
        p1 = self.page([row("AB-1")], has_more=True)
        p2 = self.page([row("AB-30")])
        code, out = self.run_ids("next", p1, p2, "--prefix", "AB")
        self.assertEqual(out.strip(), "AB-31")

    def test_refuses_an_incomplete_read(self):
        code, out = self.run_ids("next", self.page(self.rows(), has_more=True), "--prefix", "AB")
        self.assertEqual(code, 1)
        self.assertNotIn("AB-8", out)

    def test_warns_on_a_duplicate_in_the_sequence(self):
        rows = self.rows() + [dict(row("AB-7"), url=url("dup"))]
        code, out = self.run_ids("next", self.page(rows), "--prefix", "AB")
        self.assertIn("AB-7 is on more than one row", out)


class Dependents(Base):
    def test_finds_dependents_across_projects_and_url_forms(self):
        h = hexid("AB-1")
        rows = [row("AB-1", "Done"), row("AB-2", "Backlog", blocked=["AB-1"]),
                row("CD-5", "Backlog", blocked=["ZZ-1", "AB-1"]), row("AB-3", blocked=["AB-2"]),
                row("AB-4")]
        p = self.page(rows, saved=True)
        code, out = self.run_ids("dependents", p, "--url", f"https://www.notion.so/ws/Title-{h}")
        self.assertEqual(code, 0, out)
        got = [line.split("\t")[0] for line in out.strip().splitlines()]
        self.assertEqual(got, ["AB-2", "CD-5"])

    def test_none(self):
        code, out = self.run_ids("dependents", self.page([row("AB-1")]), "--url", url("AB-1"))
        self.assertEqual((code, out.strip()), (0, ""))

    def test_refuses_an_incomplete_read(self):
        p = self.page([row("AB-2", blocked=["AB-1"])], has_more=True)
        code, out = self.run_ids("dependents", p, "--url", url("AB-1"))
        self.assertEqual(code, 1)
        self.assertIn("not read to the end", out)


class PrefixFree(Base):
    def test_taken_and_free(self):
        p = self.page([row("AB-1"), row("ABC-2")])
        self.assertEqual(self.run_ids("prefix-free", p, "--prefix", "AB")[0], 1)
        self.assertEqual(self.run_ids("prefix-free", p, "--prefix", "XY")[0], 0)
        # ABC- is not AB-: a longer prefix sharing letters does not take a shorter one
        self.assertEqual(self.run_ids("prefix-free", self.page([row("ABC-2")]), "--prefix", "AB")[0], 0)

    def test_refuses_an_incomplete_read(self):
        p = self.page([row("XY-1")], has_more=True)
        self.assertEqual(self.run_ids("prefix-free", p, "--prefix", "AB")[0], 1)


class BadInput(Base):
    def test_truncated_saved_file(self):
        path = os.path.join(self.tmp.name, "bad.json")
        with open(path, "w") as f:
            json.dump([{"type": "text", "text": '{"results": [{"Story ID"'}], f)
        code, out = self.run_ids("list", path)
        self.assertEqual(code, 1)
        self.assertIn("truncated", out)

    def test_not_a_view_result(self):
        path = os.path.join(self.tmp.name, "x.json")
        with open(path, "w") as f:
            json.dump({"rows": []}, f)
        code, out = self.run_ids("list", path)
        self.assertEqual(code, 1)
        self.assertIn("not a view-mode result", out)


class InlinePage(Base):
    """LC-B15: a page under the tool's size limit comes back inline, not on disk. It
    is given as --row values with a stated count, never re-typed into a file."""

    def test_dependents_from_saved_pages_plus_an_inline_last_page(self):
        p = self.page([row("AB-1", "Done"), row("AB-2", "Backlog", blocked=["AB-1"])], has_more=True, saved=True)
        code, out = self.run_ids("dependents", p, "--url", url("AB-1"),
                                 "--inline-page", "2", "false",
                                 "--row", "CD-5", "Backlog", url("CD-5"), f"{url('ZZ-1')},{url('AB-1')}",
                                 "--row", "AB-3", "Ready", url("AB-3"), "-")
        self.assertEqual(code, 0, out)
        self.assertEqual([l.split("\t")[0] for l in out.strip().splitlines()], ["AB-2", "CD-5"])

    def test_a_whole_read_inline_needs_no_files(self):
        code, out = self.run_ids("find", "--id", "AB-3", "--inline-page", "1", "false",
                                 "--row", "AB-3", "In Progress", url("AB-3"), "-")
        self.assertEqual(code, 0, out)
        self.assertTrue(out.startswith("AB-3\tIn Progress\t"), out)

    def test_an_inline_page_saying_has_more_is_an_incomplete_read(self):
        code, out = self.run_ids("dependents", "--url", url("AB-1"), "--inline-page", "1", "true",
                                 "--row", "AB-2", "Backlog", url("AB-2"), url("AB-1"))
        self.assertEqual(code, 1)
        self.assertIn("not read to the end", out)

    def test_malformed_inline_rows_fail_loudly(self):
        cases = [
            (["--inline-page", "2", "false", "--row", "AB-2", "Backlog", url("AB-2"), "-"], "says 2 row(s) but 1"),
            (["--inline-page", "1", "false", "--row", "AB-2", "Backlog", "not-a-url", "-"], "no Notion page id in URL"),
            (["--inline-page", "1", "false", "--row", "AB-2", "Backlog", url("AB-2"), "AB-1"], "blocker 'AB-1'"),
            (["--inline-page", "1", "false", "--row", "AB-2", "Blocked by", url("AB-2"), "-"], "status 'Blocked by'"),
            (["--inline-page", "1", "no", "--row", "AB-2", "Backlog", url("AB-2"), "-"], "true or false"),
            (["--inline-page", "one", "false"], "whole number"),
            (["--row", "AB-2", "Backlog", url("AB-2"), "-"], "without --inline-page"),
            ([], "no pages"),
        ]
        for argv, needle in cases:
            with self.subTest(needle=needle):
                code, out = self.run_ids("dependents", "--url", url("AB-1"), *argv)
                self.assertEqual(code, 1, out)
                self.assertIn(needle, out)
                self.assertTrue(out.startswith("FAIL"), out)


class StoryIndex(Base):
    """LC-34: every read records Story ID -> page URL, so /lc:start and /lc:release can
    resolve an ID with a fetch and never load notion-query-data-sources. The index is
    a hint: each way it can be wrong must end in a miss (exit 3, read the view) or a
    URL whose fetched Story ID the caller checks - never a failed command."""

    def resolve(self, sid, **kw):
        return self.run_ids("resolve", "--id", sid, **kw)

    def test_a_read_records_and_resolve_answers(self):
        self.run_ids("find", self.page([row("AB-1"), row("AB-2", "In Progress")]), "--id", "AB-1")
        code, out = self.resolve("AB-2")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.strip().split("\t"), ["AB-2", "In Progress", url("AB-2")])

    def test_every_read_records_including_inline_rows_and_remember(self):
        self.run_ids("remember", "--inline-page", "1", "false", "--row", "AB-7", "Ready", url("AB-7"), "-")
        self.run_ids("next", self.page([row("AB-3")]), "--prefix", "AB")
        for sid in ("AB-7", "AB-3"):
            with self.subTest(sid=sid):
                self.assertEqual(self.resolve(sid)[0], 0)

    def test_no_index_file_is_a_miss_not_a_failure(self):
        code, out = self.resolve("AB-1")
        self.assertEqual(code, 3, out)
        self.assertTrue(out.startswith("MISS"), out)
        self.assertIn("read the view", out)

    def test_an_added_story_is_a_miss_until_a_read_sees_it(self):
        self.run_ids("list", self.page([row("AB-1")]))
        self.assertEqual(self.resolve("AB-2")[0], 3)
        self.run_ids("list", self.page([row("AB-1"), row("AB-2")]))
        self.assertEqual(self.resolve("AB-2")[0], 0)

    def test_a_renumbered_page_drops_its_old_id(self):
        self.run_ids("list", self.page([row("AB-1")]))
        moved = dict(row("AB-1"), **{"Story ID": "AB-9"})  # same page, new ID
        self.run_ids("list", self.page([moved]))
        self.assertEqual(self.resolve("AB-1")[0], 3)
        code, out = self.resolve("AB-9")
        self.assertEqual((code, out.split("\t")[2].strip()), (0, url("AB-1")))

    def test_a_deleted_story_is_dropped_by_a_complete_not_found(self):
        self.run_ids("list", self.page([row("AB-1"), row("AB-2")]))
        code, _ = self.run_ids("find", self.page([row("AB-2")]), "--id", "AB-1")
        self.assertEqual(code, 1)
        self.assertEqual(self.resolve("AB-1")[0], 3)
        self.assertEqual(self.resolve("AB-2")[0], 0)

    def test_an_incomplete_read_drops_nothing(self):
        self.run_ids("list", self.page([row("AB-1")]))
        self.run_ids("find", self.page([row("AB-2")], has_more=True), "--id", "AB-1")
        self.assertEqual(self.resolve("AB-1")[0], 0)

    def test_a_duplicate_id_is_not_recorded(self):
        twin = dict(row("AB-1"), url=url("AB-1-twin"))
        code, _ = self.run_ids("find", self.page([row("AB-1"), twin]), "--id", "AB-1")
        self.assertEqual(code, 2)
        self.assertEqual(self.resolve("AB-1")[0], 3)

    def test_a_corrupt_index_is_a_miss_and_the_next_read_repairs_it(self):
        with open(self.index, "w") as f:
            f.write('{"stories": {"AB-1": ')
        code, out = self.resolve("AB-1")
        self.assertEqual(code, 3, out)
        self.assertIn("unreadable", self.stderr)
        self.run_ids("list", self.page([row("AB-1")]))
        self.assertEqual(self.resolve("AB-1")[0], 0)

    def test_an_entry_without_a_page_url_is_ignored(self):
        with open(self.index, "w") as f:
            json.dump({"stories": {"AB-1": {"url": "nope"}, "AB-2": "x"}}, f)
        self.assertEqual(self.resolve("AB-1")[0], 3)
        self.assertEqual(self.resolve("AB-2")[0], 3)

    def test_an_unwritable_index_never_fails_the_read(self):
        env = dict(os.environ, LC_STORY_INDEX=os.path.join(self.tmp.name, "no", "such", "dir", "i.json"))
        code, out = self.run_ids("find", self.page([row("AB-1")]), "--id", "AB-1", env=env)
        self.assertEqual(code, 0, out)
        self.assertTrue(out.startswith("AB-1\t"), out)
        self.assertIn("not updated", self.stderr)

    def test_outside_a_git_repo_there_is_no_index(self):
        env = {k: v for k, v in os.environ.items() if k != "LC_STORY_INDEX" and not k.startswith("GIT_")}
        env["GIT_CEILING_DIRECTORIES"] = os.path.dirname(self.tmp.name)
        code, out = self.run_ids("find", self.page([row("AB-1")]), "--id", "AB-1", env=env, cwd=self.tmp.name)
        self.assertEqual(code, 0, out)
        code, out = self.resolve("AB-1", env=env, cwd=self.tmp.name)
        self.assertEqual(code, 3, out)
        self.assertIn("no git repo", out)

    def test_inside_a_git_repo_it_lives_in_the_git_dir_shared_by_subdirectories(self):
        repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(os.path.join(repo, "sub"))
        subprocess.run(["git", "init", "-q", repo], check=True)
        env = {k: v for k, v in os.environ.items() if k != "LC_STORY_INDEX" and not k.startswith("GIT_")}
        self.run_ids("list", self.page([row("AB-1")]), env=env, cwd=repo)
        self.assertTrue(os.path.isfile(os.path.join(repo, ".git", "lc-story-index.json")))
        self.assertEqual(self.resolve("AB-1", env=env, cwd=os.path.join(repo, "sub"))[0], 0)


class SkillText(unittest.TestCase):
    """LC-34: the commands that resolve one story try the index, check what they fetch,
    and keep the view read as the fallback. A skill that loses any of the three either
    pays for the 12k query schema again, trusts a stale entry, or fails on a miss."""

    def skill(self, name):
        with open(os.path.join(REPO, "plugins", "lc", "skills", name, "SKILL.md")) as f:
            return f.read()

    def test_start_and_release_resolve_first_verify_and_fall_back(self):
        for name in ("start", "release"):
            text = self.skill(name)
            with self.subTest(skill=name):
                self.assertIn("ids.py resolve --id", text)
                self.assertRegex(text, r"(?i)do not load `notion-query-data-sources`")
                self.assertIn("**Story ID** property is exactly", text)
                self.assertIn("`stories.dataSource`", text)
                self.assertIn("On exit 3" if name == "release" else "**Exit 3", text)
                self.assertIn("**`views.open`** in view mode", text)
                self.assertIn("ids.py find <page files...> --id <ID>", text)
                # The index comes before the read it replaces.
                self.assertLess(text.index("ids.py resolve"), text.index("**`views.open`**"))

    def test_next_records_what_it_reads(self):
        self.assertIn("ids.py remember", self.skill("next"))


if __name__ == "__main__":
    unittest.main()
