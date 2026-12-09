"""LC-31: the view reads whose rows land in context ask only for the fields they use,
and the large reads that feed a script deliberately ask for every property.

View mode returns every property of every row unless `filter_properties` names some.
A full Stories row runs to about 2,900 characters - Done when, Notes and traps and
Last session are most of it - against about 160 for Story ID, Status and Blocked by.
Where the model reads the rows itself (/lc:next, /lc:status, /lc:reconcile's open
read, /lc:doctor's one-row checks, /lc:plan's per-story road re-read) every one of
those characters sits in the conversation, so those reads name their fields.

The reads that feed ids.py, mine.py or doctor.py from a large view are the opposite
case, and are pinned the other way. In full, such a view is over the client's output
limit and is saved to a file the script reads for free; slimmed, it fits under the
limit, comes back inline, and every row has to be re-typed on the command line. So
"slim every read" is a regression for those, and this file fails if one is slimmed.
"""
import json
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(REPO, "plugins", "lc", "skills")
BOARD = os.path.join(SKILLS, "init", "board.json")

# `filter_properties` ... `["A", "B"]` on one line of a SKILL.md.
FIELDS = re.compile(r"`filter_properties`[^`\n]*?`(\[[^`\n]*\])`")
FULL_REASON = "every property and no `filter_properties`"

# skill -> text that identifies each read that must name its fields. Each marker
# must sit on exactly one line, and that line must carry a field list.
SLIM = {
    "next": ["(`views.next`) in **view mode**",
             "read **`views.road`** in view mode",
             "read the shared `ready` view with"],
    "status": ["(`views.inProgress`)", "(`views.inReview`)", "(`views.waitingExternal`)",
               "`views.next` with `page_size` 3", "(`views.yourTurn`)", "(`views.road`)",
               "the shared `board` view with"],
    "reconcile": ["query **`views.open`** in **view mode**"],
    "doctor": ["For the seven shared views", "Read `next` in full"],
    "plan": ["**Re-read the road view**"],
}

# skill -> text that identifies each large script-fed read that must stay full.
FULL = {
    "done": ["**read the shared `dependents` view"],
    "reconcile": ["**read the shared `dependents` view"],
    "groom": ["Every read in this loop is the project's **road view**"],
    "mine": ["Query the **Your turn** view"],
    "plan": ["read the shared `board` view (`views.board`"],
    "doctor": ["Page `road` to the end"],
}

# Commands that page a slimmed read must say to repeat the list: view mode drops
# back to every property on a follow-up page that does not.
REPEATS = ["next", "status", "reconcile", "doctor", "plan"]


def skill(name):
    with open(os.path.join(SKILLS, name, "SKILL.md")) as f:
        return f.read()


def one_line(name, marker):
    hits = [line for line in skill(name).splitlines() if marker in line]
    if len(hits) != 1:
        raise AssertionError(f"{name}/SKILL.md: {len(hits)} lines contain {marker!r}, expected 1")
    return hits[0]


def board_properties():
    with open(BOARD) as f:
        return {p["name"] for p in json.load(f)["stories"]["properties"]}


class SlimReads(unittest.TestCase):
    def test_each_slim_read_names_its_fields(self):
        for name, markers in SLIM.items():
            for marker in markers:
                with self.subTest(skill=name, read=marker):
                    line = one_line(name, marker)
                    self.assertRegex(line, FIELDS, f"{name}: the read at {marker!r} lost its field list")

    def test_every_named_field_is_a_board_property(self):
        props = board_properties()
        seen = 0
        for name in sorted(os.listdir(SKILLS)):
            path = os.path.join(SKILLS, name, "SKILL.md")
            if not os.path.isfile(path):
                continue
            for raw in FIELDS.findall(skill(name)):
                fields = json.loads(raw)
                seen += 1
                self.assertTrue(fields, f"{name}: an empty field list asks for nothing")
                for field in fields:
                    with self.subTest(skill=name, field=field):
                        self.assertIn(field, props, f"{name}: {field!r} is not a property in board.json")
        # Guard the guard: if the pattern stops matching, the loop above passes vacuously.
        self.assertGreaterEqual(seen, 15, "too few field lists found - has the pattern stopped matching?")

    def test_slim_commands_say_to_repeat_the_list(self):
        for name in REPEATS:
            with self.subTest(skill=name):
                self.assertIn("the same list on every follow-up page", skill(name))

    def test_slim_reads_drop_the_long_fields_they_do_not_print(self):
        # The point of the change: none of these reads asks for Done when, Notes and
        # traps or Last session unless the step uses it.
        uses = {("status", "(`views.inReview`)"): {"Last session"},
                ("reconcile", "query **`views.open`** in **view mode**"): {"Done when", "Notes and traps"}}
        for name, markers in SLIM.items():
            for marker in markers:
                line = one_line(name, marker)
                fields = set(json.loads(FIELDS.search(line).group(1)))
                allowed = uses.get((name, marker), set())
                with self.subTest(skill=name, read=marker):
                    self.assertFalse((fields & {"Done when", "Notes and traps", "Last session"}) - allowed)


class FullReads(unittest.TestCase):
    def test_large_script_fed_reads_stay_full_and_say_why(self):
        for name, markers in FULL.items():
            for marker in markers:
                with self.subTest(skill=name, read=marker):
                    line = one_line(name, marker)
                    self.assertNotRegex(line, FIELDS, f"{name}: {marker!r} feeds a script from a large view; "
                                                      "slimmed, it comes back inline and must be re-typed")
                    self.assertIn(FULL_REASON, line, f"{name}: {marker!r} lost the reason it reads every property")


if __name__ == "__main__":
    unittest.main()
