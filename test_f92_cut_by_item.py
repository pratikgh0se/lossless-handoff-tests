"""F92.c-f Files touched by folder, cut by item, cut note and facts file, health. ACs 309-324 of docs/spec.md.
Code-blind: written from the F92 text only. Black-box: the hooks run like the F35 to F38 tests (temp HOME, HANDOFF_HOOKS_DIR).

Calibration. The spec asks for fixtures of an exact size ("300 characters over the cap", "all files and 2 of 5 commands must go").
The size of a handoff is only known by running the hook, so each test finds its fixture by running it:
- the knob is the length of the agent body (300 to 5,000 characters; the agent section is never cut), 1 character per step;
- when the knob alone does not reach far enough, the paths of `cwd` and of the transcript (both written in the never-cut
  header and footer) are made longer in steps of about 600 characters (`pad`);
- `smallest` finds, by bisection, the smallest knob whose handoff is in the wanted state. Items go one at a time, so the
  smallest knob that removed at least N items removed exactly N items.
"""
import os, re, shutil, stat, unittest

from helpers import *
import test_f35 as f35
import test_f36 as f36
import test_f38_fresh_summary as f38
import test_f45_no_silent_miss as f45
from test_content import git

NOTE = "Cut to fit the size limit: "
FILES_H = "## Files touched (last 30)"
BASH_H = "## Last Bash commands"
GIT_H = "## Git"
TASK_H = "## Task state"
OPEN_H = "## Open tasks"
ASST_H = "## Last assistant message"
USERS_H = "## Last user messages (oldest first)"
FAKE_KEY = "sk-ant-api03-" + "FAKE" * 10
FAKE_BODY = "api03-" + "FAKE" * 10


def sect(t, head):
    """Body lines of one `## ` section; the cut note and the footer end it. None when the heading is absent."""
    lines = t.split("\n")
    if head not in lines:
        return None
    out = []
    for l in lines[lines.index(head) + 1:]:
        if l.startswith("## ") or l.startswith(NOTE) or l.startswith("Full transcript: "):
            break
        out.append(l)
    return "\n".join(out)


def marks(t, head, rx):
    s = sect(t, head)
    return [] if s is None else re.findall(rx, s)


def files_in(t):
    return marks(t, FILES_H, r"(?<![A-Za-z0-9])f(\d\d)x")


def cmds_in(t):
    return marks(t, BASH_H, r"cmd(\d)_")


def tasks_in(t):
    return marks(t, TASK_H, r"\[(\w+)\] tsk(\d)_")


def users_in(t):
    # no space after the number: the AC 90 fixture (f38.OverCap) writes `U00uuu...`
    return marks(t, USERS_H, r"(?m)^- U(\d\d)")


def note_lines(t):
    return [l for l in t.split("\n") if l.startswith(NOTE)]


def parse_note(tc, t):
    """(items, facts path) of the one cut note; items = [(section, d, n)]."""
    ls = note_lines(t)
    tc.assertEqual(len(ls), 1, "expected one cut note: %r" % ls)
    m = re.match(r"^Cut to fit the size limit: (.+)\. All facts: (\S+)$", ls[0])
    tc.assertIsNotNone(m, ls[0])
    items = []
    for part in m.group(1).split(", "):
        mm = re.match(r"^(.+) (\d+) of (\d+)$", part)
        tc.assertIsNotNone(mm, part)
        items.append((mm.group(1), int(mm.group(2)), int(mm.group(3))))
    return items, m.group(2)


def fixture_entries(nf=30, fw=40, nb=5, bl=170, statuses=("pending",) * 3, nu=8, ul=600, al=1700, key=None, edits=None):
    """The transcript of a heavy session. Markers: U<nn> user messages, f<nn> files (oldest first), cmd<n>_ commands,
    tsk<n>_ tasks. A file name is `fw` characters long."""
    e = [user("U%02d " % i + "u" * ul) for i in range(nu)]
    if edits is None:
        edits = ["/zz/dir/" + ("f%02d" % i) + "x" * (fw - 6) + ".py" for i in range(nf)]
    e += [tool("Edit", file_path=p) for p in edits]
    for i, _ in enumerate(statuses, 1):
        e.append(tool("TaskCreate", subject="tsk%d_" % i + "t" * 100))
    for i, s in enumerate(statuses, 1):
        if s != "pending":
            e.append(tool("TaskUpdate", taskId=str(i), status=s))
    for i in range(nb):
        c = "cmd%d_ " % i
        if key and i == 2:
            c += "export TOKEN=" + key + " "
        e.append(tool("Bash", command=c + "x" * bl))
    e.append(asst("A" * al))
    return e


class Footer:
    def before_footer(self, t):
        lines = t.rstrip("\n").split("\n")
        self.assertTrue(lines[-1].startswith("Full transcript: "), lines[-1])
        return lines[-2]


class Cut(f36.F36):
    def setUp(self):
        super().setUp()
        self.home = os.path.realpath(self.home)
        self.hd = os.path.join(self.home, ".local", "state", "claude-handoffs")
        self.pad(0)

    def pad(self, k):
        """cwd (a git repo with one untracked file) and transcript path get `k` long folder names each."""
        tp = os.path.join(self.tmp, *["q%d%s" % (i, "d" * 197) for i in range(k)])
        os.makedirs(tp, exist_ok=True)
        self.tpath = os.path.join(tp, "t.jsonl")
        self.cwd = os.path.join(self.tmp, *["w%d%s" % (i, "d" * 197) for i in range(k)], "repo")
        os.makedirs(self.cwd, exist_ok=True)
        git(self.cwd, "init", "-q")
        with open(os.path.join(self.cwd, "dirty.txt"), "w") as f:
            f.write("x")

    def go(self, entries, agent=300, cwd=None, extra=None, sid="S"):
        self.write_transcript(entries)
        self.put_agent("L" * agent, age_min=1)
        e = {"HANDOFF_SUMMARY": "0"}
        e.update(extra or {})
        r = self.run_pre(self.payload(sid, cwd=cwd or self.cwd), fallback="0", extra=e)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        return self.latest(sid)

    def smallest(self, run, pred, hi, what):
        self.assertFalse(pred(run(0)), "fixture invalid: the wanted state is there at knob 0 (%s)" % what)
        self.assertTrue(pred(run(hi)), "fixture invalid: the knob range is too small (%s)" % what)
        lo, h = 0, hi
        while lo + 1 < h:
            m = (lo + h) // 2
            if pred(run(m)):
                h = m
            else:
                lo = m
        return h, run(h)

    def calib(self, build, pred, what, hi=4700):
        for k in range(5):
            self.pad(k)
            if pred(self.go(build(), 300 + hi)):
                break
        else:
            self.fail("fixture invalid: cannot reach the wanted state (%s)" % what)
        return self.smallest(lambda x: self.go(build(), 300 + x), pred, hi, what)

    def over_by(self, extra, **kw):
        """A heavy fixture whose uncut file would be CAP + `extra` characters (linear in the agent length)."""
        self.pad(0)
        e = fixture_entries(**kw)
        s1 = len(self.go(e, 300))
        s2 = len(self.go(e, 1300))
        self.assertEqual(s2 - s1, 1000, "fixture invalid: the size is not linear in the agent length (cut already?)")
        self.assertLess(s2, CAP, "fixture invalid: the file is cut before the calibration point")
        n = 300 + (CAP + extra - s1)
        self.assertTrue(300 <= n <= 5000, "fixture invalid: agent length %d" % n)
        return e, n

    def facts_path(self, sid="S"):
        return os.path.join(self.hd, sid + "-facts.md")

    def note_path_ok(self, p, sid="S"):
        fp = self.facts_path(sid)
        self.assertIn(p, (fp, fp.replace(self.home, "~", 1)))

    def before_footer(self, t):
        lines = t.rstrip("\n").split("\n")
        self.assertTrue(lines[-1].startswith("Full transcript: "), lines[-1])
        return lines[-2]


# ---------------------------------------------------------------- AC 309-311 Files touched grouped by folder
class FilesGrouped(Cut):
    def setUp(self):
        super().setUp()
        self.root = os.path.realpath(self.tmp)
        self.proj = os.path.join(self.root, "r", "proj")
        os.makedirs(self.proj)

    def files_text(self, paths):
        self.write_transcript([user("go")] + [tool("Edit", file_path=p) for p in paths] + [asst("ok")])
        r = self.run_pre(self.payload("S", cwd=self.proj), fallback="0", extra={"HANDOFF_SUMMARY": "0"})
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        return self.latest("S")

    def test_ac309_grouped_shortened_and_ordered(self):
        p = self.proj
        t = self.files_text([p + "/src/a.py", self.home + "/notes/n.md", "/tmp/x/t.txt", p + "/src/b.py", p + "/top.md"])
        self.assertEqual(sect(t, FILES_H).strip("\n").split("\n"),
                         ["- ~/notes/: n.md", "- /tmp/x/: t.txt", "- src/: a.py, b.py", "- ./: top.md"])

    def test_ac309_heading_stays_with_last_30(self):
        t = self.files_text([self.proj + "/a.py"])
        self.assertEqual(sect(t, FILES_H).strip("\n"), "- ./: a.py")

    def test_ac310_35_files_name_the_last_30(self):
        t = self.files_text(["/zz/dir/f%02dx.py" % i for i in range(35)])
        names = re.findall(r"f(\d\d)x\.py", sect(t, FILES_H))
        self.assertEqual(names, ["%02d" % i for i in range(5, 35)])

    def test_ac310_the_names_are_in_one_folder_line(self):
        t = self.files_text(["/zz/dir/f%02dx.py" % i for i in range(35)])
        lines = [l for l in sect(t, FILES_H).split("\n") if l.strip()]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("- /zz/dir/: f05x.py, f06x.py, "), lines[0])
        self.assertTrue(lines[0].endswith(", f34x.py"), lines[0])

    def test_ac311_a_file_edited_twice_is_named_once_at_its_last_edit(self):
        t = self.files_text(["/zz/dir/a.py", "/zz/dir/b.py", "/zz/dir/a.py"])
        self.assertEqual(sect(t, FILES_H).strip("\n").split("\n"), ["- /zz/dir/: b.py, a.py"])

    def test_ac311_folders_are_ordered_by_their_newest_file(self):
        t = self.files_text(["/zz/one/a.py", "/zz/two/b.py", "/zz/one/c.py"])
        self.assertEqual(sect(t, FILES_H).strip("\n").split("\n"), ["- /zz/two/: b.py", "- /zz/one/: a.py, c.py"])


# ---------------------------------------------------------------- AC 312 cut by item, files first
class CutFiles(Cut):
    def ac312(self, **kw):
        e, n = self.over_by(300, **kw)
        return e, n, self.go(e, n)

    def test_ac312_files_items_go_oldest_first_and_the_heading_stays(self):
        e, n, t = self.ac312()
        self.assertLessEqual(len(t), CAP)
        self.assertIn(FILES_H + "\n", t)
        names = files_in(t)
        self.assertIn("29", names)
        self.assertNotIn("00", names)
        self.assertGreater(len(names), 0)
        self.assertLess(len(names), 30)
        self.assertEqual(names, ["%02d" % i for i in range(30 - len(names), 30)], "the newest files stay, in touch order")

    def test_ac312_other_sections_keep_all_their_items(self):
        e, n, t = self.ac312()
        self.assertIn(FILES_H + "\n", t)
        self.assertTrue(note_lines(t), "something was cut, so the note is there")
        self.assertEqual(cmds_in(t), ["0", "1", "2", "3", "4"])
        self.assertEqual(len(tasks_in(t)), 3)
        self.assertIn(GIT_H + "\n", t)
        self.assertIn("dirty.txt", sect(t, GIT_H))
        self.assertIn(OPEN_H + "\n", t)
        self.assertIn(ASST_H + "\n", t)
        self.assertEqual(users_in(t), ["%02d" % i for i in range(8)])

    # ---------------------------------------------------------------- AC 319 cut note
    def test_ac319_note_is_directly_before_the_footer_line(self):
        e, n, t = self.ac312()
        d = 30 - len(files_in(t))
        self.assertGreater(d, 0)
        line = self.before_footer(t)
        self.assertTrue(line.startswith(NOTE), line)
        items, p = parse_note(self, t)
        self.assertEqual(items, [("Files touched", d, 30)])
        self.note_path_ok(p)
        self.assertEqual(line, "%sFiles touched %d of 30. All facts: %s" % (NOTE, d, p))

    # ---------------------------------------------------------------- AC 321 facts file
    def test_ac321_facts_file_is_private_uncut_and_redacted(self):
        e, n = self.over_by(300, key=FAKE_KEY)
        t = self.go(e, n)
        fp = self.facts_path()
        self.assertTrue(os.path.isfile(fp), os.listdir(self.hd))
        self.assertEqual(stat.S_IMODE(os.stat(fp).st_mode), 0o600)
        facts = open(fp).read()
        self.assertTrue(facts.split("\n")[0].startswith("# Facts (uncut) for session "), facts[:200])
        self.assertEqual(sorted(set(re.findall(r"(?<![A-Za-z0-9])f(\d\d)x", facts))), ["%02d" % i for i in range(30)])
        self.assertNotIn(FAKE_BODY, facts)
        self.assertLessEqual(len(facts), 30000)
        self.assertIn("cmd2_", facts)
        self.assertLess(len(files_in(t)), 30)

    def test_ac321_facts_file_has_every_section_in_full_in_the_grouped_form(self):
        e, n, t = self.ac312()
        facts = open(self.facts_path()).read()
        for h in (USERS_H, FILES_H, TASK_H, OPEN_H, GIT_H, BASH_H, ASST_H):
            self.assertIn(h + "\n", facts, h)
        self.assertEqual(cmds_in(facts), ["0", "1", "2", "3", "4"])
        self.assertEqual(users_in(facts), ["%02d" % i for i in range(8)])
        self.assertIn("- /zz/dir/: f00x", facts)
        self.assertNotIn("## Background agents", facts, "the fixture has no background agent")
        heads = [h for h in EIGHT if h != "## Background agents"]
        for h in heads:
            self.assertIn(h + "\n", facts, h)
        pos = [facts.index(h) for h in heads]
        self.assertEqual(pos, sorted(pos), "F35.D order")

    # ---------------------------------------------------------------- AC 322 nothing cut, no note, no old facts file
    def test_ac322_a_later_run_under_the_cap_removes_the_note_and_the_facts_file(self):
        e, n, t = self.ac312()
        self.assertTrue(os.path.isfile(self.facts_path()))
        t2 = self.go(fixture_entries(nf=3, nb=2, nu=2), 300)
        self.assertEqual(note_lines(t2), [])
        self.assertFalse([l for l in t2.split("\n") if l.startswith("Cut to fit")])
        self.assertFalse(os.path.exists(self.facts_path()), os.listdir(self.hd))

    def test_ac322_an_uncut_run_writes_no_facts_file(self):
        self.go(fixture_entries(nf=3, nb=2, nu=2), 300)
        self.assertFalse(os.path.exists(self.facts_path()))

    # ---------------------------------------------------------------- AC 323 never injected
    def test_ac323_no_session_start_output_holds_the_first_line_of_the_facts_file(self):
        e, n, t = self.ac312()
        first = open(self.facts_path()).read().split("\n")[0]
        self.assertTrue(first.startswith("# Facts (uncut) for session "))
        pl = {"session_id": "S", "cwd": self.cwd, "hook_event_name": "SessionStart", "source": "compact",
              "transcript_path": self.tpath}
        for args in (("--part", "1"), ("--part", "2"), ("--part", "3"),
                     ("--ledger", "--part", "1"), ("--ledger", "--part", "2"), ("--ledger", "--part", "3")):
            with self.subTest(args):
                r = self.run_post(pl, args=args)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertNotIn(first, r.stdout)
                self.assertNotIn("Facts (uncut)", r.stdout)
        # the cut note is just before the footer, so it is in the last part that holds handoff text (part 1 or 2)
        outs = [self.run_post(pl, args=("--part", p)).stdout for p in "123"]
        self.assertTrue(any(NOTE in o for o in outs), "the handoff parts carry the cut note")

    # ---------------------------------------------------------------- AC 324 health
    def test_ac324_health_of_a_cut_inside_a_section(self):
        e, n, t = self.ac312()
        d = 30 - len(files_in(t))
        h = self.health()
        self.assertEqual(h["dropped_sections"], [])
        self.assertEqual(h["dropped_items"], d)
        self.assertIs(h["truncated"], True)

    def test_ac324_health_of_an_uncut_handoff(self):
        self.go(fixture_entries(nf=3, nb=2, nu=2), 300)
        h = self.health()
        self.assertIs(h["truncated"], False)
        self.assertEqual(h["dropped_sections"], [])
        self.assertEqual(h["dropped_items"], 0)


# ---------------------------------------------------------------- AC 313 files all gone, then commands
class CutBash(Cut):
    def ac313(self, **kw):
        build = lambda: fixture_entries(**kw)
        pred = lambda t: FILES_H not in t and len(cmds_in(t)) <= 3
        x, t = self.calib(build, pred, "all files and 2 of 5 commands go")
        return x, t

    def test_ac313_files_heading_goes_with_its_last_item_and_the_3_newest_commands_stay(self):
        x, t = self.ac313()
        self.assertLessEqual(len(t), CAP)
        self.assertNotIn("## Files touched", t)
        self.assertIn(BASH_H + "\n", t)
        self.assertEqual(cmds_in(t), ["2", "3", "4"])
        self.assertIn(GIT_H + "\n", t)
        self.assertEqual(len(tasks_in(t)), 3)

    def test_ac320_note_names_files_30_of_30_and_commands_2_of_5(self):
        x, t = self.ac313()
        items, p = parse_note(self, t)
        self.assertEqual(items, [("Files touched", 30, 30), ("Last Bash commands", 2, 5)])
        self.note_path_ok(p)
        self.assertEqual(self.before_footer(t),
                         "%sFiles touched 30 of 30, Last Bash commands 2 of 5. All facts: %s" % (NOTE, p))

    def test_ac324_health_row_of_the_ac313_handoff(self):
        x, t = self.ac313()
        h = self.health()
        self.assertIs(h["truncated"], True)
        self.assertEqual(h["dropped_sections"], ["files"])
        self.assertEqual(h["dropped_items"], 32)

    def test_ac324_dropped_sections_are_in_the_f37_order(self):
        build = lambda: fixture_entries()
        pred = lambda t: GIT_H not in t
        x, t = self.calib(build, pred, "files, commands and git go")
        h = self.health()
        self.assertEqual(h["dropped_sections"], ["files", "bash", "git"])
        items, _ = parse_note(self, t)
        self.assertEqual(h["dropped_items"], sum(d for _, d, _ in items))
        self.assertEqual([i[0] for i in items], ["Files touched", "Last Bash commands", "Git"])
        self.assertEqual(items[2][1:], (1, 1), "the Git section is one item")


# ---------------------------------------------------------------- AC 314 task lines, completed first
class CutTasks(Cut):
    ST = ("completed", "in_progress", "completed", "completed", "in_progress", "completed", "completed", "in_progress",
          "completed")

    def ac314(self):
        build = lambda: fixture_entries(statuses=self.ST)
        pred = lambda t: len(tasks_in(t)) <= 5
        return self.calib(build, pred, "4 task lines go")

    def test_ac314_completed_task_lines_go_first_each_group_from_the_top(self):
        x, t = self.ac314()
        self.assertLessEqual(len(t), CAP)
        self.assertNotIn("## Files touched", t)
        self.assertNotIn(BASH_H, t)
        self.assertNotIn(GIT_H + "\n", t)
        self.assertIn(TASK_H + "\n", t)
        got = tasks_in(t)
        self.assertEqual(got, [("in_progress", "2"), ("in_progress", "5"), ("completed", "7"), ("in_progress", "8"),
                               ("completed", "9")])

    def test_ac314_note_and_the_open_tasks_section(self):
        x, t = self.ac314()
        items, p = parse_note(self, t)
        self.assertEqual(items, [("Files touched", 30, 30), ("Last Bash commands", 5, 5), ("Git", 1, 1),
                                 ("Task state", 4, 9)])
        self.assertIn(OPEN_H + "\n", t)
        self.assertEqual(len(re.findall(r"tsk\d_", sect(t, OPEN_H))), 3)
        h = self.health()
        self.assertEqual(h["dropped_sections"], ["files", "bash", "git"])
        self.assertEqual(h["dropped_items"], 30 + 5 + 1 + 4)


# ---------------------------------------------------------------- AC 315 user messages go last, after the summary
class CutUsers(Footer, f38.OverCap):
    # the inherited AC 90 tests run in test_f38_fresh_summary.py, not here
    test_ac90_baseline_has_the_facts_sections_and_full_summary = None
    test_ac90_facts_dropped_then_summary_shortened_user_messages_kept = None
    test_ac90_summary_disappears_before_user_messages_are_dropped = None
    test_ac90_last_user_messages_dropped_only_last = None

    def smallest_c(self):
        users = lambda t: len(users_in(t))
        self.assertEqual(users(self.run_c(0)), 8)
        self.assertLessEqual(users(self.run_c(self.HI)), 6, "fixture invalid: knob range too small")
        lo, h = 0, self.HI
        while lo + 1 < h:
            m = (lo + h) // 2
            if users(self.run_c(m)) <= 6:
                h = m
            else:
                lo = m
        return h, self.run_c(h)

    def test_ac315_two_of_eight_user_messages_go_oldest_first(self):
        c, t = self.smallest_c()
        self.assertLessEqual(len(t), CAP)
        self.assertIn(USERS_H + "\n", t)
        self.assertEqual(users_in(t), ["%02d" % i for i in range(2, 8)])
        self.assertEqual([h for h in EIGHT if h in t], [EIGHT[0]])
        self.assertIn("L" * self.AGENT, t)

    def test_ac315_the_summary_is_shortened_or_gone_as_in_ac90(self):
        c, t = self.smallest_c()
        s = self.sec(t, SUMMARY_H)
        if s is not None:
            s = s.rstrip("\n")
            self.assertLess(len(s), 4000)
            self.assertTrue(s.endswith("..."))
        self.assertNotIn(SUMMARY_FAIL, t)

    def test_ac315_note_names_every_section_in_f37_order_and_the_user_messages_last(self):
        c, t = self.smallest_c()
        items, p = parse_note(self, t)
        want = [re.sub(r" \(.*\)$", "", h[3:]) for h in DROP37 if h in self.base]
        self.assertEqual([i[0] for i in items], want)
        for name, d, n in items[:-1]:
            self.assertEqual(d, n, name)
        self.assertEqual(items[-1], ("Last user messages", 2, 8))
        self.assertEqual(self.before_footer(t).split(". All facts: ")[0].split(", ")[-1], "Last user messages 2 of 8")
        self.note_path_ok_main(p)

    def note_path_ok_main(self, p):
        fp = os.path.join(self.hd, "S-facts.md")
        self.assertIn(p, (fp, fp.replace(self.home, "~", 1)))

    def test_ac315_health_counts_all_removed_items(self):
        c, t = self.smallest_c()
        h = self.health()
        items, _ = parse_note(self, t)
        self.assertEqual(h["dropped_items"], sum(d for _, d, _ in items))
        order = ["files", "bash", "git", "tasks", "assistant", "background_agents", "open_tasks"]
        self.assertEqual(h["dropped_sections"], [s for s in order if s in h["dropped_sections"]], "F37.2 order")
        self.assertGreaterEqual(len(h["dropped_sections"]), 5)
        self.assertNotIn("user_messages", h["dropped_sections"], "a section whose heading stays is not dropped")
        self.assertIs(h["truncated"], True)


# ---------------------------------------------------------------- AC 316 not a change when under the cap
class UnderCap(Cut):
    def small(self):
        self.pad(0)
        p = self.cwd
        e = [user("hello one"), user("hello two")]
        e += [tool("Edit", file_path=p + "/a/x.py"), tool("Edit", file_path="/zz/dir/y.py")]
        e += [tool("Bash", command="ls -la"), tool("TaskCreate", subject="s1"), tool("TaskCreate", subject="s2"),
              tool("TaskUpdate", taskId="1", status="completed"), asst("done now")]
        self.write_transcript(e)
        r = self.run_pre(self.payload("S", cwd=p), fallback="0", extra={"HANDOFF_SUMMARY": "0"})
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        return self.latest("S")

    SHORT = ('- recall: earlier chats in this project are searchable word for word: python3 ~/.claude/hooks/recall.py '
             'search "<words or regex>". The full recall rule is injected one time at each session start, with the '
             'project decisions.')

    def golden(self, t, files):
        tm = re.search(r"(?m)^- time: (.+)$", t).group(1)
        return ("# Handoff (pre-compaction)\n- session: S\n- cwd: %s\n- trigger: auto\n- time: %s\n- transcript: %s\n"
                "- authority: the user's latest words > Project decisions > Agent handoff > Fresh summary > Claude "
                "Code's summary > Facts. If two disagree, the newer statement from the user wins; if unsure, ask.\n"
                "%s\n\n## Last user messages (oldest first)\n- hello one\n- hello two\n\n%s\n\n## Task state\n"
                "- [completed] s1\n- [pending] s2\n\n## Open tasks\n- [pending] s2\n\n## Git\n- branch: %s\n```\n"
                "?? dirty.txt\n```\n\n## Last Bash commands\n- `ls -la`\n\n## Last assistant message\ndone now\n\n"
                "Full transcript: %s. Read it for exact details before guessing.\n"
                % (self.cwd, tm, self.tpath, self.SHORT, files, self.branch(), self.tpath))

    def branch(self):
        return self._branch

    def test_ac316_under_the_cap_only_the_recall_line_and_files_touched_change(self):
        t = self.small()
        self._branch = re.search(r"(?m)^## Git\n- branch: (.+)$", t).group(1)
        files = "%s\n- a/: x.py\n- /zz/dir/: y.py" % FILES_H
        self.assertEqual(t, self.golden(t, files))

    def test_ac316_unchanged_parts_are_byte_equal_to_the_old_file(self):
        """Not a change: every part but the recall line and the Files touched section is as in hooks 1.25.0."""
        t = self.small()
        self._branch = re.search(r"(?m)^## Git\n- branch: (.+)$", t).group(1)
        files = "%s\n- a/: x.py\n- /zz/dir/: y.py" % FILES_H
        want = self.golden(t, files)

        def strip(s):
            s = re.sub(r"(?m)^- recall: .*\n", "", s)
            return re.sub(r"(?s)## Files touched \(last 30\)\n.*?\n\n(?=## )", "", s)
        self.assertEqual(strip(t), strip(want))

    def test_ac316_no_note_no_facts_file_and_the_health_row_is_clean(self):
        t = self.small()
        self.assertEqual(note_lines(t), [])
        self.assertFalse(os.path.exists(self.facts_path()))
        h = self.health()
        self.assertIs(h["truncated"], False)
        self.assertEqual(h["dropped_sections"], [])
        self.assertEqual(h["dropped_items"], 0)


# ---------------------------------------------------------------- AC 317 fail-safe line is never removed
class FailSafe(Cut):
    def faulted_over_cap(self):
        """Handoff with the files section faulted, made over the cap on any platform. The size depends on the length of
        the temp path (macOS /var/folders is long, Linux /tmp is short), so the paths are padded (`pad`, about 400
        characters a step) until the hook cuts something; a cut note proves the file was over the cap."""
        e = fixture_entries()
        t = ""
        for k in range(0, 13):
            self.pad(k)
            t = self.go(e, 5000, extra={"HANDOFF_TEST_FAULT": "files"})
            if note_lines(t):
                break
        self.assertTrue(note_lines(t), "fixture invalid: not over the cap")
        return t

    def test_ac317_the_replacement_line_stays_when_the_file_is_over_the_cap(self):
        t = self.faulted_over_cap()
        self.assertLessEqual(len(t), CAP)
        self.assertEqual(t.count("(section files unavailable: RuntimeError)"), 1)
        self.assertNotIn(FILES_H, t)
        self.assertTrue(note_lines(t), "the file was over the cap, so something was cut and named")
        items, _ = parse_note(self, t)
        self.assertNotIn("Files touched", [i[0] for i in items], "the replacement line is not an item")
        self.assertEqual(self.health()["errors"], ["files"])

    def test_ac317_note_counts_in_the_cap(self):
        t = self.faulted_over_cap()
        self.assertLessEqual(len(t), CAP)
        self.assertTrue(t.rstrip("\n").split("\n")[-2].startswith(NOTE))


# ---------------------------------------------------------------- AC 318 recovered handoff
class Recovered(Footer, f45.F45Base):
    def entries(self):
        # light enough that the file is under the 9,300 cap at knob 0 (F92.c made the files section much smaller than
        # before); the knob (the cwd length) then pushes it over the cap until 29 of 30 files have gone
        e = fixture_entries(nf=30, fw=120, nb=5, nu=8, ul=100)
        return e + [dict(f45.BOUNDARY, timestamp=f45.iso(-60)), user(f45.POST_MSG), asst("ok")]

    def run_c(self, c):
        shutil.rmtree(self.hd, ignore_errors=True)
        self.write_transcript(self.entries())
        pl = self.compact_payload()
        pl["cwd"] = "/" + "d" * c if c else self.tmp
        ctx = self.part_ctx(1, pl)
        self.assertTrue(ctx.startswith("HANDOFF RECOVERED:"), ctx[:200])
        with open(os.path.join(self.hd, f45.SID + "-latest.md")) as f:
            return f.read()

    def smallest_c(self):
        pred = lambda t: len(marks(t, FILES_H, r"(?<![A-Za-z0-9])f(\d\d)x")) <= 1
        hi = 9000
        self.assertFalse(pred(self.run_c(0)), "fixture invalid: the files are cut at knob 0")
        self.assertTrue(pred(self.run_c(hi)), "fixture invalid: the knob range is too small")
        lo, h = 0, hi
        while lo + 1 < h:
            m = (lo + h) // 2
            if pred(self.run_c(m)):
                h = m
            else:
                lo = m
        return h, self.run_c(h)

    def test_ac318_recovered_file_is_within_9300_and_cuts_by_item(self):
        c, t = self.smallest_c()
        self.assertLessEqual(len(t), 9300)
        self.assertIn(FILES_H + "\n", t, "the heading stays while 1 item is left")
        self.assertEqual(files_in(t), ["29"])
        self.assertNotIn("00", files_in(t))
        self.assertIn(BASH_H + "\n", t)
        self.assertEqual(cmds_in(t), ["0", "1", "2", "3", "4"])
        self.assertIn(TASK_H + "\n", t)

    def test_ac318_recovered_note_names_the_files_cut(self):
        c, t = self.smallest_c()
        items, p = parse_note(self, t)
        self.assertEqual(items, [("Files touched", 29, 30)])
        self.assertEqual(self.before_footer(t), "%sFiles touched 29 of 30. All facts: %s" % (NOTE, p))
        self.assertTrue(os.path.isfile(os.path.join(self.hd, f45.SID + "-facts.md")))


if __name__ == "__main__":
    unittest.main()
