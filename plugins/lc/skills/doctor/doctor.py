#!/usr/bin/env python3
"""Launch Control - check a repo's config for the regressions that fail silently.

    doctor.py [--repo DIR] --views FILE --stories FILE --projects FILE   full check
    doctor.py [--repo DIR] --local-only     config and git only, no board

Exits 1 if any check fails, 0 if every check that ran passed.

This script cannot reach Notion: the plugin talks to the board through the MCP
connection, which only the session has. So /lc:doctor queries the views and hands
the results over in FILE, a JSON object keyed by view name. Each value is one page,
or a list of pages in order, and each page is one of:

    {"error": "<what the query said>"}         the view did not resolve
    {"file": "<path>"}                         a saved raw view-mode result
    {"resolved": true}                         an inline result for a shared view,
                                               whose rows are never inspected
    {"count": 2, "rows": [["APP-1", "Done"], ...], "hasMore": false}
                                               an inline road, next or open page: how many
                                               rows it held, and each one's Story ID
                                               and Status, stated rather than re-typed

`count` is checked against `rows`, so a dropped row is a FAIL, not a quiet pass.

--stories and --projects are fetch results for the two databases in the form
`init.py check` reads: the file the tool saved, or - for a result that came back
inline - a text file holding only its <data-source-state> block and its <view>
blocks, the only parts read. They hold each data source's schema and
every view's configuration, which are compared with init/board.json by the same
code `init.py check` uses (boardcheck.py). When the plugin's board.json moves on, an
existing board does not, and this is where that shows up as a named failure.

Every check here was a real failure that went unnoticed until someone tripped on it.
"""
import argparse
import collections
import json
import os
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True  # importing boardcheck must not litter the installed plugin
# boardcheck imports nothing from here or from init.py, so this is not a cycle even
# though init.py imports this file.
from boardcheck import (spec, unwrap_saved, hex_id, ds_uuid, configure, repair, PROJECT_VIEWS,  # noqa: E402
                        project_view_spec, column,
                        parse_database, check_properties, check_view)

HERE = os.path.dirname(os.path.abspath(__file__))
INIT_PY = os.path.normpath(os.path.join(HERE, "..", "init", "init.py"))
VIEW_KEYS = ("ready", "inProgress", "inReview", "waitingExternal", "yourTurn", "board", "dependents",
             "road", "next", "open")
# Shared views added after the first boards were provisioned. A config without one
# gets a migration line naming the view to create, not a bare "missing key".
LATE_SHARED = ("dependents",)

failures = []


class CheckError(Exception):
    """A failure this script anticipated, phrased for the person reading the output.

    These scripts set the exit code, so the verdict is theirs and not the session's.
    A traceback satisfies "exits non-zero" while telling the reader nothing about
    what to fix, so every expected failure is raised as this and printed as a FAIL.
    """


def ok(msg):
    print(f"  ok    {msg}")


def fail(msg):
    failures.append(msg)
    print(f"  FAIL  {msg}")


def skip(msg):
    print(f"  skip  {msg}")


def load_json(path):
    with open(path) as f:
        return json.load(f)


def read_json(path, what):
    """load_json, but every way it can fail comes back as a sentence naming `what`.

    The saved view files are written by the session from an MCP result, so missing
    and half-written are both routine - a truncated file is the one that used to
    surface as a bare JSONDecodeError twenty frames down."""
    try:
        return load_json(path)
    except FileNotFoundError:
        raise CheckError(f"{what} not found: {path}") from None
    except IsADirectoryError:
        raise CheckError(f"{what} is a directory, not a file: {path}") from None
    except UnicodeDecodeError as e:
        raise CheckError(f"{what} is not text: {path} ({e})") from None
    except json.JSONDecodeError as e:
        raise CheckError(f"{what} is not valid JSON - truncated or half-written? "
                         f"{path} (line {e.lineno} column {e.colno}: {e.msg})") from None
    except OSError as e:
        raise CheckError(f"{what} could not be read: {path} ({e.strerror or e})") from None


def load_result(path, what="saved view result"):
    """A saved query result as a JSON object, from either form the tool writes."""
    data = unwrap_saved(read_json(path, what))
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as e:
            # The outer file parsed, so the payload string inside it is the truncated
            # half. Say which layer failed - they look identical from the error alone.
            raise CheckError(f"{what} holds a content block whose text is not valid JSON - "
                             f"truncated? {path} (line {e.lineno} column {e.colno}: {e.msg})") from None
    if not isinstance(data, dict):
        raise CheckError(f"{what} is {type(data).__name__}, not a query result object: {path}")
    return data


CLAUDE_MD_MAX_LINES = 15
REPEAT_WORDS = 8


def words(text):
    return re.findall(r"[a-z0-9]+(?:['.][a-z0-9]+)*", (text or "").lower())


def repeated_run(a, b, n=REPEAT_WORDS):
    """The first run of n words that a and b share, or "" - a pasted copy, not a paraphrase."""
    wb = words(b)
    runs = {tuple(wb[i:i + n]) for i in range(len(wb) - n + 1)}
    wa = words(a)
    for i in range(len(wa) - n + 1):
        if tuple(wa[i:i + n]) in runs:
            return " ".join(wa[i:i + n])
    return ""


def claude_md_section(path):
    """(first line number, line count) of CLAUDE.md's Launch Control section, or None.

    The section runs from a heading naming Launch Control to the next heading at the
    same or a higher level, or a `---` rule; trailing blank lines are not counted."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (FileNotFoundError, IsADirectoryError, UnicodeDecodeError):
        return None
    fence = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fence = not fence
        m = None if fence else re.match(r"(#{1,6})\s+.*launch control", line, re.I)
        if not m:
            continue
        level, end, inner = len(m.group(1)), len(lines), False
        for j in range(i + 1, len(lines)):
            if lines[j].lstrip().startswith("```"):
                inner = not inner
            if inner:
                continue
            h = re.match(r"(#{1,6})\s", lines[j])
            if (h and len(h.group(1)) <= level) or lines[j].strip() == "---":
                end = j
                break
        while end > i + 1 and not lines[end - 1].strip():
            end -= 1
        return i + 1, end - i
    return None


def notion_id(url):
    """The 32-hex database id in a notion.so URL, dashes stripped."""
    path = (url or "").split("?", 1)[0].replace("-", "")
    m = re.findall(r"[0-9a-f]{32}", path)
    return m[-1] if m else ""


def git_env():
    """An environment where git cannot stop and ask a human anything.

    doctor runs unattended inside a session. GIT_TERMINAL_PROMPT=0 makes git fail
    instead of prompting for HTTPS credentials; ssh does its own prompting for a
    passphrase-locked key and ignores that, so BatchMode covers the SSH remotes.
    An already-set GIT_SSH_COMMAND is the user's, so it is left alone."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    return env


def git(repo, *args):
    """git's stdout, or "" if the command failed for any reason.

    Callers treat "" as "could not determine", which is the honest answer whether
    git is missing, the remote hung, or the command simply returned non-zero. Every
    one of these used to leave the script as a stack trace."""
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                           timeout=30, stdin=subprocess.DEVNULL, env=git_env())
    except subprocess.TimeoutExpired:
        return ""          # a network call to an unreachable remote
    except (FileNotFoundError, NotADirectoryError):
        return ""          # git is not installed, or --repo is not a directory
    except OSError:
        return ""          # no permission to exec, fork failed, ...
    return r.stdout.strip() if r.returncode == 0 else ""


def remote_default_branch(repo):
    """Ask the remote first. origin/HEAD is only as fresh as the last clone or
    `git remote set-head`, and a rename on the host does not update it."""
    out = git(repo, "ls-remote", "--symref", "origin", "HEAD")
    m = re.search(r"^ref: refs/heads/(\S+)\s+HEAD", out, re.M)
    if m:
        return m.group(1), "remote"
    local = git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if local.startswith("origin/"):
        return local[len("origin/"):], "origin/HEAD, remote unreachable"
    return "", ""


def read_page(page, base):
    """Return ([(story_id, status)], has_more, error) for one page of a view result.

    Never raises: the caller turns `error` into a FAIL naming the view, which is more
    use than a traceback from inside a JSON parse two files away."""
    if not isinstance(page, dict):
        return None, False, f"page entry is {type(page).__name__}, not an object"
    if "error" in page:
        return None, False, str(page["error"])
    if "file" in page:
        path = os.path.join(base, str(page["file"]))
        try:
            raw = load_result(path)
        except CheckError as e:
            return None, False, str(e)
        rows = raw.get("results")
        if not isinstance(rows, list):
            return None, False, (f"saved view result has no `results` list "
                                 f"({'missing' if rows is None else type(rows).__name__}): {path}")
        if not all(isinstance(r, dict) for r in rows):
            return None, False, f"saved view result has a row that is not an object: {path}"
        rows = [(str(r.get("Story ID") or ""), str(r.get("Status") or "")) for r in rows]
        return rows, bool(raw.get("has_more")), None
    if page.get("resolved") is True and len(page) == 1:
        return [], False, None
    if "rows" in page:
        pairs = page["rows"]
        if not isinstance(pairs, list) or not all(
                isinstance(p, (list, tuple)) and len(p) == 2 for p in pairs):
            return None, False, "`rows` must be a list of [story id, status] pairs"
        count = page.get("count")
        if not isinstance(count, int) or isinstance(count, bool):
            return None, False, ("an inline page needs `count`, the number of rows the result held - "
                                 "without it a dropped row cannot be noticed")
        if count != len(pairs):
            return None, False, (f"inline page says count {count} but gives {len(pairs)} row(s) - "
                                 f"state every row of the result")
        if not isinstance(page.get("hasMore"), bool):
            return None, False, "an inline page needs `hasMore`, true or false, as the result said"
        return [(str(i or ""), str(s or "")) for i, s in pairs], page["hasMore"], None
    return None, False, f"unrecognised page entry {sorted(page)}"


def check_schema(cfg, stories_path, projects_path):
    """Hold the board this repo is on to board.json: every property, and every view
    in the config. A board provisioned by an older plugin keeps its old schema when
    the plugin updates, and nothing else notices until a command misbehaves."""
    missing = [f"--{k}" for k, v in (("stories", stories_path), ("projects", projects_path)) if not v]
    if missing:
        fail(f"board schema was not checked - pass {' and '.join(missing)} "
             "(a check that did not run is not a pass)")
        return
    s = spec()
    ds_urls = {k: (cfg.get(k) or {}).get("dataSource") or "" for k in ("projects", "stories")}
    parsed = {}
    for k, path in (("projects", projects_path), ("stories", stories_path)):
        try:
            parsed[k] = parse_database(path)
        except (OSError, ValueError) as e:
            fail(f"{k}: could not read the fetch result: {e}")
            continue
        have = ds_uuid(parsed[k][0].get("url"))
        if not ds_uuid(ds_urls[k]):
            fail(f"{k}: no {k}.dataSource in the config to check the fetch against")
        elif have != ds_uuid(ds_urls[k]):
            fail(f"{k}: {path} is data source {have or '(unknown)'}, "
                 f"but {k}.dataSource is {ds_uuid(ds_urls[k])} - fetch {k}.database")
            del parsed[k]
            continue
        # A lost property is fixed on the board; init.py ddl prints its definition.
        ddl = (f"python3 {INIT_PY} ddl projects" if k == "projects"
               else f"python3 {INIT_PY} ddl stories --projects-ds {ds_urls['projects'] or '<projects data source>'}")
        targets = {t: ds_uuid(ds_urls[t]) or f"<{t} data source>" for t in ("projects", "stories")}
        check_properties(s[k]["title"], s[k], parsed[k][0], ds_urls, ok,
                         lambda m, ddl=ddl: fail(f"{m} - fix it on the board to match board.json; "
                                                 f"`{ddl}` prints every property's definition"),
                         missing_fix=lambda p, k=k, targets=targets: (
                             f"add it by running update-data-source on {k}.dataSource with "
                             f"`ADD COLUMN {column(p, targets)}`"))
    if "stories" not in parsed:
        return

    views = parsed["stories"][1]
    config_views = cfg.get("views") or {}
    for v in s["views"]:
        if config_views.get(v["key"]):
            check_view(v["key"], v, config_views[v["key"]], views, ok,
                       lambda m, v=v: fail(f"{m} - {repair(v)} "
                                           f"(`python3 {INIT_PY} views` prints every view's configure line)"))
    page = hex_id(cfg.get("projectPageId"))
    key = cfg.get("project") or "<project key>"
    url = f"https://www.notion.so/{page}"
    for w in PROJECT_VIEWS:
        if not config_views.get(w):
            continue
        if not page:
            skip(f"views.{w} filter - no projectPageId in the config to compare it with")
            continue
        pv = project_view_spec(w, key, url, s)
        check_view(w, pv, config_views[w], views, ok,
                   lambda m, pv=pv, w=w: fail(f"{m} - {repair(pv)} "
                                              f"(`python3 {INIT_PY} views --{w} --key {key} --project-url {url}` prints it)"))


def missing_next(cfg):
    """The migration line for a config from before the per-project next view (0.10.0).

    Its absence is a FAIL, not a skip: /lc:next without it falls back to reading the
    whole road, which works but is the slow path, and nothing else would ever say so."""
    page = hex_id(cfg.get("projectPageId"))
    key = cfg.get("project") or "<project key>"
    url = f"https://www.notion.so/{page}" if page else "<this project's Projects page URL>"
    pv = project_view_spec("next", key, url)
    return (f"views.next is missing - a board provisioned before 0.10.0 has no per-project next view, so /lc:next "
            f"falls back to reading the whole road. Create a table view on the Stories database named {pv['name']!r}, "
            f"configured as `{configure(pv)}`, and add its URL to views.next "
            f"(`python3 {INIT_PY} views --next --key {key} --project-url {url}` prints it)")


def missing_open(cfg):
    """The migration line for a config from before the per-project open view (0.14.0).

    A FAIL, like a missing next view: /lc:start and /lc:reconcile without it fall
    back to reading the whole road, Done rows and all, and that read only grows."""
    page = hex_id(cfg.get("projectPageId"))
    key = cfg.get("project") or "<project key>"
    url = f"https://www.notion.so/{page}" if page else "<this project's Projects page URL>"
    pv = project_view_spec("open", key, url)
    return (f"views.open is missing - a board provisioned before 0.14.0 has no per-project open view, so /lc:start "
            f"and /lc:reconcile fall back to reading the whole road, every Done row included. Create a table view on "
            f"the Stories database named {pv['name']!r}, configured as `{configure(pv)}`, and add its URL to views.open "
            f"(`python3 {INIT_PY} views --open --key {key} --project-url {url}` prints it)")


def missing_shared(k):
    """The migration line for a shared view a board provisioned earlier never got.

    Shared means one per board: create it once and add the same URL to views.<k> in
    every repo config on that board."""
    v = next(v for v in spec()["views"] if v["key"] == k)
    return (f"views.{k} is missing - a board provisioned before 0.14.0 has no {v['name']!r} view, so /lc:done and "
            f"/lc:reconcile fall back to paging the whole board view, every project's Done rows included, to find "
            f"what a closed story unblocks. Create a {v['type']} view on the Stories database named {v['name']!r}, "
            f"configured as `{configure(v)}`, and add its URL to views.{k} in every repo config on this board "
            f"(`python3 {INIT_PY} views` prints it)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", default=os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--views", help="JSON file of view query results, see above")
    mode.add_argument("--local-only", action="store_true", help="skip every check that needs the board")
    ap.add_argument("--stories", help="fetch result for the Stories database, see above")
    ap.add_argument("--projects", help="fetch result for the Projects database, see above")
    args = ap.parse_args()

    repo = os.path.abspath(args.repo)
    claude = os.path.join(repo, ".claude")
    print(f"Launch Control doctor -> {repo}")

    try:
        cfg = read_json(os.path.join(claude, "launch-control.json"), ".claude/launch-control.json")
    except CheckError as e:
        print(f"  FAIL  {e}")
        return 1
    if not isinstance(cfg, dict):
        print(f"  FAIL  .claude/launch-control.json must be an object, not {type(cfg).__name__}")
        return 1
    local = {}
    local_path = os.path.join(claude, "launch-control.local.json")
    if os.path.exists(local_path):
        try:
            local = read_json(local_path, "launch-control.local.json")
        except CheckError as e:
            fail(str(e))
        if not isinstance(local, dict):
            fail(f"launch-control.local.json must be an object, not {type(local).__name__}")
            local = {}

    prefix = cfg.get("prefix") or ""
    if not prefix:
        fail("no `prefix` - every command filters on it")

    # ------------------------------------------------------------------ views
    print("\nViews in config")
    views = cfg.get("views") or {}
    missing = [k for k in VIEW_KEYS if not views.get(k)]
    migrations = [k for k in missing if k in ("next", "open") + LATE_SHARED]
    for k in migrations:
        fail(missing_next(cfg) if k == "next" else missing_open(cfg) if k == "open" else missing_shared(k))
        missing.remove(k)
    if missing:
        fail(f"missing view keys: {', '.join(missing)}")
    elif not migrations:
        ok(f"all {len(VIEW_KEYS)} view keys present")
    db = notion_id((cfg.get("stories") or {}).get("database"))
    for k in VIEW_KEYS:
        url = views.get(k)
        if url and db and notion_id(url) != db:
            fail(f"views.{k} points at a database other than stories.database")
        if url and "v=" not in url:
            fail(f"views.{k} has no ?v= view id - it opens the database, not a view")

    # -------------------------------------------------------------------- git
    print("\nGit")
    g = cfg.get("git") or {}
    if g.get("enabled") is False:
        skip("git.enabled is false - base branch not used")
    elif shutil.which("git") is None:
        # Distinguished from the next branch on purpose: both used to arrive as the
        # same "not a git repository", which sends the reader to fix the wrong thing.
        fail("git is not on PATH, but git.enabled is not false - install git, or set git.enabled false")
    elif not git(repo, "rev-parse", "--git-dir"):
        fail("not a git repository, but git.enabled is not false")
    else:
        base = g.get("baseBranch") or ""
        actual, source = remote_default_branch(repo)
        if not actual:
            fail("could not determine the default branch (no reachable origin, no origin/HEAD)")
        elif base != actual:
            fail(f"git.baseBranch is {base or '(unset)'!r} but the default branch is {actual!r} ({source})")
        else:
            ok(f"git.baseBranch {base!r} matches the default branch ({source})")

    # ------------------------------------------------------------------ board
    print("\nBoard")
    status = None  # Story ID -> Status on this project's road, once read
    if args.local_only:
        skip("view resolution, road scoping and duplicate IDs - run with --views for a full check")
    else:
        base_dir = os.path.dirname(os.path.abspath(args.views))
        results = read_json(args.views, "the --views file")
        if not isinstance(results, dict):
            raise CheckError(f"the --views file must be an object keyed by view name, "
                             f"not {type(results).__name__}: {args.views}")
        for k in VIEW_KEYS:
            if not views.get(k):
                continue
            pages = results.get(k)
            if pages is None:
                fail(f"views.{k} was not queried - a check that did not run is not a pass")
                continue
            pages = pages if isinstance(pages, list) else [pages]
            rows, has_more, error = [], False, None
            for p in pages:
                page_rows, has_more, error = read_page(p, base_dir)
                if error:
                    break
                rows += page_rows
            if error:
                fail(f"views.{k} did not resolve: {error}")
                continue
            if k in ("road", "next", "open") and any(isinstance(p, dict) and "resolved" in p for p in pages):
                fail(f"views.{k} was given as {{\"resolved\": true}} - its rows are checked, so give "
                     f"the saved file or an inline page's count and rows")
                continue
            if k == "next":
                # This project's alone, like the road, but it may well be empty: a
                # project with nothing Ready is not a scoping bug.
                foreign = sorted({i or "(blank)" for i, _ in rows if not i.startswith(f"{prefix}-")})
                not_ready = sorted({i for i, st in rows if st and st != "Ready"})
                if foreign:
                    fail(f"views.next returned Story IDs outside {prefix}-: {', '.join(foreign)}")
                if not_ready:
                    fail(f"views.next returned stories that are not Ready: {', '.join(not_ready)}")
                if not (foreign or not_ready):
                    ok(f"views.next resolves ({len(rows)} row{'' if len(rows) == 1 else 's'}, all {prefix}- and Ready)")
                continue
            if k == "open":
                # This project's, and never a Done row: a Done row here means the
                # Status filter is gone and the read grows with history again.
                foreign = sorted({i or "(blank)" for i, _ in rows if not i.startswith(f"{prefix}-")})
                done = sorted({i for i, st in rows if st == "Done"})
                if has_more:
                    fail("views.open was not read to the last page - pass every page")
                if foreign:
                    fail(f"views.open returned Story IDs outside {prefix}-: {', '.join(foreign)}")
                if done:
                    fail(f"views.open returned Done stories: {', '.join(done)}")
                if not (foreign or done or has_more):
                    ok(f"views.open resolves ({len(rows)} row{'' if len(rows) == 1 else 's'}, all {prefix}- and not Done)")
                continue
            if k != "road":
                # The other seven are shared across projects by design, so they may be
                # empty and may hold other prefixes. Resolving is all they owe.
                ok(f"views.{k} resolves ({len(rows)} row{'' if len(rows) == 1 else 's'})")
                continue
            if has_more:
                fail("views.road was not read to the last page - duplicates cannot be ruled out")
            if not rows:
                fail("views.road returned zero rows - a scoping bug reads exactly like a clean board")
                continue
            ids = [i for i, _ in rows]
            foreign = sorted({i or "(blank)" for i in ids if not i.startswith(f"{prefix}-")})
            if foreign:
                fail(f"views.road returned Story IDs outside {prefix}-: {', '.join(foreign)}")
            else:
                ok(f"views.road resolves, {len(rows)} rows, all {prefix}-")
            dupes = sorted(i for i, n in collections.Counter(i for i in ids if i).items() if n > 1)
            if dupes:
                fail(f"Story ID on more than one row: {', '.join(dupes)}")
            else:
                ok("no Story ID appears on two rows")
            status = dict(rows)

    # ----------------------------------------------------------- board schema
    print("\nBoard schema against board.json")
    if args.local_only:
        skip("properties and view filters - run with --stories and --projects for a full check")
    else:
        check_schema(cfg, args.stories, args.projects)

    # ---------------------------------------------------------------- notices
    print("\nStanding notices")
    # Notices are read as current fact at the start of every session. Naming a story
    # that is already Done is the signature of in-flight state that outlived its
    # flight: "until that lands" about something that landed. An open story is a
    # fair pointer, so only finished or unknown ones fail.
    id_re = re.compile(rf"\b{re.escape(prefix)}-[A-Z]?\d+\b") if prefix else None
    clean = True
    for label, text in (
        ("launch-control.json notice", cfg.get("notice")),
        ("launch-control.local.json notice", local.get("notice")),
        ("git.notes", g.get("notes")),
    ):
        ids = sorted(set(id_re.findall(text or ""))) if id_re else []
        if not ids:
            continue
        if status is None:
            clean = False
            skip(f"{label} names {', '.join(ids)} - whether they are Done needs the board")
            continue
        done = [i for i in ids if status.get(i) == "Done"]
        unknown = [i for i in ids if i not in status]
        if done:
            clean = False
            fail(f"{label} names Done stories {', '.join(done)} - reword it as a standing fact, or drop it")
        if unknown:
            clean = False
            fail(f"{label} names {', '.join(unknown)}, which the road view does not have")
        still_open = [f"{i} ({status[i]})" for i in ids if i in status and status[i] != "Done"]
        if still_open:
            ok(f"{label} also names open stories, which is fine: {', '.join(still_open)}")
    if clean:
        ok("no notice names a finished story")

    # A notice is read at session start; git.notes is read by /lc:done when it ships.
    # A passage pasted into both is read twice, and the copies drift apart.
    notes = (local.get("git") if isinstance(local.get("git"), dict) else g).get("notes")
    for label, text in (("launch-control.json notice", cfg.get("notice")),
                        ("launch-control.local.json notice", local.get("notice"))):
        shared = repeated_run(text, notes)
        if shared:
            fail(f"{label} repeats git.notes (\"{shared}...\") - keep it in one of the two")
    if not repeated_run(cfg.get("notice"), notes) and not repeated_run(local.get("notice"), notes):
        ok("no notice repeats git.notes")

    # ------------------------------------------------------------- CLAUDE.md
    print("\nCLAUDE.md")
    # The plugin's skills and SessionStart hook carry the commands and the general
    # rules. A hand-written copy in CLAUDE.md loads into every session in the repo,
    # board or not, and goes stale the next time the plugin changes.
    section = claude_md_section(os.path.join(repo, "CLAUDE.md"))
    if section is None:
        ok("no Launch Control section in CLAUDE.md")
    else:
        start, n = section
        if n > CLAUDE_MD_MAX_LINES:
            fail(f"CLAUDE.md's Launch Control section (line {start}) is {n} lines, over {CLAUDE_MD_MAX_LINES} - "
                 "keep where work is tracked, the prefix and what is true only of this repo; "
                 "the plugin already says the rest")
        else:
            ok(f"CLAUDE.md's Launch Control section is {n} lines")

    print()
    if failures:
        print(f"{len(failures)} problem(s).")
        return 1
    print("Clean." if not args.local_only else "Clean locally. The board was not checked.")
    return 0


def cli():
    """Backstop: an anticipated failure raised anywhere below is still a FAIL line.

    The specific call sites phrase their own errors; this only guarantees that none
    of them can reach the user as a traceback if a new one is added without one."""
    try:
        return main()
    except CheckError as e:
        print(f"\n  FAIL  {e}")
        return 1
    except KeyboardInterrupt:
        print("\n  FAIL  interrupted")
        return 130


if __name__ == "__main__":
    sys.exit(cli())
