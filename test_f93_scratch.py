"""F93.a-F93.d Scratch sessions stay out of the live state. ACs 330-349 and 358 of docs/spec.md.
Code-blind: written from the F93 text only. Black-box: the commands run as in the F44 and F54 tests (temp HOME).

Layout of every fixture (temp HOME = $H, $T = the realpath of the temp folder that holds $H):
- state folder  $H/.local/state/claude-handoffs
- scratch root  $T/scr, always set with HANDOFF_SCRATCH_ROOTS (the machine's real temp folder never decides a result)
- S1 = $T/scr/p1 (scratch by R1), R1 = $H/proj (a real project: under $H, outside $T/scr)

Path length. No size in these tests depends on the length of the temp path. Keys come from the key rule of F39.1 on the
real path of the cwd. The clean-up fixtures are made by the product itself (recall.py index and nodes --backfill into
a separate state folder), then copied into the fixture state, so the file formats are the product's own formats.
"""
import hashlib, json, os, re, shutil, sqlite3, subprocess, sys, tempfile, time, unittest

from helpers import HookCase, HOOKS_DIR, PRE, POST, REPO
from test_f44_recall import slug, key_for, FakeEmbed
from test_f54_nodes import Fx, node_id
from test_content import git

RECALL = os.path.join(HOOKS_DIR, "recall.py")
CLOSED = "http://127.0.0.1:9"
WORD = "ZEBRAQUARTZ"
LHB = "lhbench-20261118T203008-full-s1000-A"
CANARY = "handoff-canary-e2e1-00F2"


def tree(root):
    """{relative path: ('d',) or ('f', size, sha1)} of everything under root (root itself may be absent)."""
    out = {}
    if not os.path.exists(root):
        return out
    for d, dirs, files in os.walk(root):
        for n in dirs:
            p = os.path.join(d, n)
            out[os.path.relpath(p, root)] = ("d",)
        for n in files:
            p = os.path.join(d, n)
            if os.path.islink(p):
                out[os.path.relpath(p, root)] = ("l", os.readlink(p))
                continue
            with open(p, "rb") as f:
                data = f.read()
            out[os.path.relpath(p, root)] = ("f", len(data), hashlib.sha1(data).hexdigest())
    return out


class ScrBase(HookCase):
    LEDGER_ENV = "0"

    def setUp(self):
        super().setUp()
        self.T = os.path.realpath(self.tmp)
        self.H = os.path.join(self.T, "home")
        self.home = self.H
        self.hd = os.path.join(self.H, ".local", "state", "claude-handoffs")
        self.SCR = os.path.join(self.T, "scr")
        os.makedirs(self.SCR)
        self.S1 = self.mkdir(self.SCR, "p1")
        self.R1 = self.mkdir(self.H, "proj")
        self.nsid = 0

    # ---- env and runs
    def renv(self, extra=None):
        e = {"HOME": self.H, "PATH": self.bin, "LANG": "C.UTF-8", "TZ": "UTC", "RECALL_EMBED_URL": CLOSED,
             "HANDOFF_SUMMARY": "0", "HANDOFF_LEDGER": "0", "HANDOFF_SCRATCH_ROOTS": self.SCR}
        e.update(extra or {})
        return {k: v for k, v in e.items() if v is not None}

    def env(self, fallback="0", extra=None):  # PreCompact and SessionStart runs of HookCase use the same env
        e = self.renv({"HANDOFF_COMPACT_STEER": "0"})
        if fallback is not None:
            e["HANDOFF_HAIKU_FALLBACK"] = fallback
        e.update(extra or {})
        return {k: v for k, v in e.items() if v is not None}

    def rc(self, *args, extra=None, stdin=None, timeout=90):
        return subprocess.run([sys.executable, RECALL, *args], capture_output=True, text=True, env=self.renv(extra),
                              input=stdin if stdin is not None else "", timeout=timeout, cwd=self.tmp)

    def ok(self, *args, extra=None, stdin=None):
        r = self.rc(*args, extra=extra, stdin=stdin)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return r.stdout

    # ---- fixtures
    def mkdir(self, *parts):
        p = os.path.join(*parts)
        os.makedirs(p, exist_ok=True)
        return p

    def sid(self):
        self.nsid += 1
        return "f93%05d-0000-4000-8000-000000000001" % self.nsid

    def transcript(self, cwd, word=WORD, boundary=False, folder=None, sid=None):
        """One transcript of `cwd` under $H/.claude/projects; every entry has the cwd field. Returns (path, Fx)."""
        sid = sid or self.sid()
        path = os.path.join(self.H, ".claude", "projects", slug(folder or cwd), sid + ".jsonl")
        fx = Fx(path, cwd, sid=sid)
        fx.user("Please remember the special word %s for the next step" % word)
        fx.asst("Understood, the special word is %s" % word)
        if boundary:
            fx.boundary()
            fx.live()
        fx.write()
        return path, fx

    def key(self, cwd):
        return key_for(cwd)

    def state_names(self, hd=None):
        out = []
        for sub in ("projects", "recall"):
            d = os.path.join(hd or self.hd, sub)
            if os.path.isdir(d):
                out += [sub + "/" + n for n in os.listdir(d)]
        return sorted(out)

    def names_for(self, cwd, hd=None):
        k = self.key(cwd)
        return [n for n in self.state_names(hd) if n.split("/", 1)[1].startswith(k)]

    def assert_no_state(self, cwd, hd=None):
        self.assertEqual(self.names_for(cwd, hd), [])

    def assert_state_empty(self, hd=None):
        """Strict reading of F93.b: the run created no folder and no file under the state folder."""
        self.assertEqual(sorted(tree(hd or self.hd)), [])

    def skipped_line(self, cwd):
        return "index skipped: scratch session (%s)" % cwd


# ---------------------------------------------------------------- AC 330-333: skip and no state
class Skip(ScrBase):
    def test_ac330_index_cwd_skips_scratch_and_creates_nothing(self):
        self.transcript(self.S1)
        r = self.rc("index", "--cwd", self.S1)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout.split("\n"), [self.skipped_line(self.S1), ""], r.stdout)
        self.assert_no_state(self.S1)
        self.assert_state_empty()

    def test_ac330_no_lock_file_and_no_recall_folder(self):
        self.transcript(self.S1)
        self.rc("index", "--cwd", self.S1)
        self.assertFalse(os.path.exists(os.path.join(self.hd, "recall")), self.state_names())
        self.assertFalse(os.path.exists(os.path.join(self.hd, "projects")), self.state_names())

    def test_ac330_the_line_names_the_cwd_as_given_after_realpath_of_the_folder(self):
        # a cwd given through a symlink that points into the scratch root is still scratch (paths are compared after realpath)
        link = os.path.join(self.T, "lnk")
        os.symlink(self.SCR, link)
        via = os.path.join(link, "p1")
        r = self.rc("index", "--cwd", via)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.count("\n"), 1, r.stdout)
        self.assertTrue(r.stdout.startswith("index skipped: scratch session ("), r.stdout)
        self.assert_state_empty()

    def test_ac331_session_end_prints_nothing_and_starts_no_index(self):
        self.transcript(self.S1)
        r = self.rc("session-end", stdin=json.dumps({"cwd": self.S1}))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        log = os.path.join(self.hd, "recall", "index.log")
        before = os.path.getsize(log) if os.path.exists(log) else None
        time.sleep(3)
        self.assert_no_state(self.S1)
        self.assert_state_empty()
        after = os.path.getsize(log) if os.path.exists(log) else None
        self.assertEqual(after, before)

    def test_ac331_session_end_with_the_full_payload_also_skips(self):
        self.transcript(self.S1)
        payload = {"session_id": "x", "cwd": self.S1, "hook_event_name": "SessionEnd"}
        r = self.rc("session-end", stdin=json.dumps(payload))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        time.sleep(3)
        self.assert_state_empty()

    def test_ac331_control_a_real_project_session_end_still_indexes(self):
        self.transcript(self.R1)
        r = self.rc("session-end", stdin=json.dumps({"cwd": self.R1}))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        sq = os.path.join(self.hd, "recall", self.key(self.R1) + ".sqlite")
        log = os.path.join(self.hd, "recall", "index.log")
        deadline = time.time() + 30
        while time.time() < deadline and not (os.path.exists(sq) or os.path.exists(log)):
            time.sleep(0.3)
        self.assertTrue(os.path.exists(sq) or os.path.exists(log), "no detached indexer observed for a real project")

    def test_ac332_opt_in_indexes_the_scratch_session(self):
        self.transcript(self.S1)
        r = self.rc("index", "--cwd", self.S1, extra={"HANDOFF_INDEX_SCRATCH": "1"})
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertNotIn("index skipped: scratch session",r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(self.hd, "recall", self.key(self.S1) + ".sqlite")), self.state_names())

    def test_ac332_only_the_exact_value_1_opts_in(self):
        self.transcript(self.S1)
        for val in ("0", "true", "yes", "", "11"):
            r = self.rc("index", "--cwd", self.S1, extra={"HANDOFF_INDEX_SCRATCH": val})
            self.assertEqual(r.stdout, self.skipped_line(self.S1) + "\n", (val, r.stdout))
        self.assert_state_empty()

    def test_ac332_opt_in_session_end_indexes(self):
        self.transcript(self.S1)
        r = self.rc("session-end", stdin=json.dumps({"cwd": self.S1}), extra={"HANDOFF_INDEX_SCRATCH": "1"})
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        sq = os.path.join(self.hd, "recall", self.key(self.S1) + ".sqlite")
        log = os.path.join(self.hd, "recall", "index.log")
        deadline = time.time() + 30
        while time.time() < deadline and not (os.path.exists(sq) or os.path.exists(log)):
            time.sleep(0.3)
        self.assertTrue(os.path.exists(sq) or os.path.exists(log))

    def test_ac333_real_project_index_and_search_are_unchanged(self):
        self.transcript(self.R1, boundary=True)
        out = self.ok("index", "--cwd", self.R1)
        self.assertNotIn("index skipped: scratch session",out)
        self.assertTrue(os.path.isfile(os.path.join(self.hd, "recall", self.key(self.R1) + ".sqlite")), self.state_names())
        found = self.ok("search", "--cwd", self.R1, WORD)
        self.assertIn(WORD, found)

    def test_ac333_real_project_map_creates_one_leaf(self):
        self.transcript(self.R1, boundary=True)
        self.ok("map", "--cwd", self.R1)
        p = os.path.join(self.hd, "projects", self.key(self.R1), "nodes.jsonl")
        self.assertTrue(os.path.isfile(p), self.state_names())
        rows = [json.loads(l) for l in open(p).read().split("\n") if l.strip()]
        self.assertEqual([r["kind"] for r in rows], ["leaf"], rows)


# ---------------------------------------------------------------- AC 334: R2 by folder name
class ByName(ScrBase):
    def test_ac334_bench_and_canary_names_are_skipped_outside_the_scratch_root(self):
        for name in (LHB, CANARY):
            cwd = self.mkdir(self.H, "work", name)
            self.transcript(cwd)
            r = self.rc("index", "--cwd", cwd)
            self.assertEqual((r.returncode, r.stderr), (0, ""))
            self.assertEqual(r.stdout, self.skipped_line(cwd) + "\n", name)
            self.assert_no_state(cwd)
        self.assert_state_empty()

    def test_ac334_similar_names_are_not_skipped(self):
        for name in ("lhbench-notes", "proj", "canary-notes"):
            cwd = self.mkdir(self.H, "work", name)
            self.transcript(cwd)
            out = self.ok("index", "--cwd", cwd)
            self.assertNotIn("index skipped: scratch session",out, name)
            self.assertTrue(os.path.isfile(os.path.join(self.hd, "recall", self.key(cwd) + ".sqlite")), (name, self.state_names()))

    def test_ac334_name_rule_has_the_exact_shape(self):
        # 8 digits, T, 6 digits, then a dash; the canary prefix needs its dash
        for name in ("lhbench-2026111T203008-x", "lhbench-20261118T20300-x", "lhbench-20261118T203008x",
                     "lhoo-20261118-x", "handoff-canary", "xhandoff-canary-1", "xlhbench-20261118T203008-x"):
            cwd = self.mkdir(self.H, "work", name)
            self.transcript(cwd)
            out = self.ok("index", "--cwd", cwd)
            self.assertNotIn("index skipped: scratch session",out, name)
        for name in ("lhoo-20261118T160603-18000232-A", "lhbench-20261118T203008-"):
            cwd = self.mkdir(self.H, "work", name)
            r = self.rc("index", "--cwd", cwd)
            self.assertEqual(r.stdout, self.skipped_line(cwd) + "\n", name)

    def test_ac334_name_rule_tests_the_last_part_only(self):
        # the folder name is the last part of the path: a bench name higher up does not count
        cwd = self.mkdir(self.H, "work", LHB, "inner")
        self.transcript(cwd)
        out = self.ok("index", "--cwd", cwd)
        self.assertNotIn("index skipped: scratch session",out)

    def test_ac334_project_root_is_tested_as_well_as_the_cwd(self):
        # F93.a: one of the cwd and the project root is enough. Root named like a bench run, cwd a plain subfolder.
        root = self.mkdir(self.H, "work", LHB)
        git(root, "init", "-q")
        sub = self.mkdir(root, "sub")
        self.transcript(sub)
        r = self.rc("index", "--cwd", sub)
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertEqual(r.stdout, self.skipped_line(sub) + "\n", r.stdout)
        self.assert_state_empty()

    def test_ac334_cwd_name_counts_when_the_root_is_a_real_project(self):
        root = self.mkdir(self.H, "projg")
        git(root, "init", "-q")
        sub = self.mkdir(root, CANARY)
        self.transcript(sub)
        r = self.rc("index", "--cwd", sub)
        self.assertEqual(r.stdout, self.skipped_line(sub) + "\n", r.stdout)
        self.assert_state_empty()

    def test_ac334_project_root_under_the_scratch_root_counts(self):
        root = self.mkdir(self.SCR, "g9")
        git(root, "init", "-q")
        sub = self.mkdir(root, "sub")
        self.transcript(sub)
        r = self.rc("index", "--cwd", sub)
        self.assertEqual(r.stdout, self.skipped_line(sub) + "\n", r.stdout)
        self.assert_state_empty()


# ---------------------------------------------------------------- AC 335: index --all
class IndexAll(ScrBase):
    """The count `indexed <k> of <n>` is k = 0 when the embedding backend is down (F44.13, AC 168). These tests use the
    fake embedding server of the F44 tests, so they do not depend on a backend on the machine."""

    def setUp(self):
        super().setUp()
        self.fe = FakeEmbed()
        self.addCleanup(self.fe.stop)

    def all(self, extra=None):
        e = {"RECALL_EMBED_URL": self.fe.url}
        e.update(extra or {})
        return self.rc("index", "--all", extra=e)

    def test_ac335_index_all_leaves_out_the_scratch_project(self):
        s1g = self.mkdir(self.SCR, "g1")
        r1g = self.mkdir(self.H, "projg")
        for p in (s1g, r1g):
            git(p, "init", "-q")
        self.transcript(s1g)
        self.transcript(r1g)
        r = self.all()
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        lines = r.stdout.rstrip("\n").split("\n")
        self.assertEqual(len([l for l in lines if l.startswith(r1g + ": ")]), 1, r.stdout)
        self.assertEqual([l for l in lines if s1g in l], [], r.stdout)
        self.assertEqual(lines[-1], "indexed 1 of 1 projects", r.stdout)
        rec = os.path.join(self.hd, "recall")
        self.assertEqual(sorted(n for n in os.listdir(rec) if n.endswith(".sqlite")), [self.key(r1g) + ".sqlite"])
        self.assertEqual([n for n in os.listdir(rec) if n.startswith(self.key(s1g))], [])

    def test_ac335_only_scratch_projects_gives_zero_of_zero(self):
        s1g = self.mkdir(self.SCR, "g1")
        git(s1g, "init", "-q")
        self.transcript(s1g)
        self.transcript(self.mkdir(self.H, "work", LHB))
        r = self.all()
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertEqual(r.stdout.rstrip("\n").split("\n")[-1], "indexed 0 of 0 projects", r.stdout)
        self.assert_state_empty()

    def test_ac335_opt_in_indexes_the_scratch_project_too(self):
        s1g = self.mkdir(self.SCR, "g1")
        r1g = self.mkdir(self.H, "projg")
        for p in (s1g, r1g):
            git(p, "init", "-q")
        self.transcript(s1g)
        self.transcript(r1g)
        r = self.all({"HANDOFF_INDEX_SCRATCH": "1"})
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertEqual(r.stdout.rstrip("\n").split("\n")[-1], "indexed 2 of 2 projects", r.stdout)

    def test_ac335_a_project_with_a_bench_name_is_left_out_of_the_count(self):
        bench = self.mkdir(self.H, "work", LHB)
        git(bench, "init", "-q")
        r1g = self.mkdir(self.H, "projg")
        git(r1g, "init", "-q")
        self.transcript(bench)
        self.transcript(r1g)
        r = self.all()
        lines = r.stdout.rstrip("\n").split("\n")
        self.assertEqual(lines[-1], "indexed 1 of 1 projects", r.stdout)
        self.assertEqual([l for l in lines if bench in l], [], r.stdout)


# ---------------------------------------------------------------- AC 336-338: map, nodes, prove, inject
class NoNodes(ScrBase):
    def setUp(self):
        super().setUp()
        self.path, self.fx = self.transcript(self.S1, boundary=True)
        self.k = self.key(self.S1)

    def no_folder(self):
        self.assertFalse(os.path.exists(os.path.join(self.hd, "projects", self.k)), self.state_names())

    def test_ac336_map_creates_no_project_folder(self):
        r = self.rc("map", "--cwd", self.S1)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertNotIn("Traceback", r.stdout)
        self.no_folder()

    def test_ac336_nodes_backfill_creates_no_project_folder(self):
        r = self.rc("nodes", "--backfill", "--cwd", self.S1)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.no_folder()

    def test_ac336_describe_creates_no_project_folder(self):
        r = self.rc("describe", self.fx.info[0]["id"], "--cwd", self.S1)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.no_folder()

    def test_ac336_search_finds_the_word_and_creates_no_folder(self):
        r = self.rc("search", "--cwd", self.S1, WORD)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertIn(WORD, r.stdout)
        self.no_folder()

    def test_ac336_search_with_the_keyword_flag_also_creates_no_folder(self):
        r = self.rc("search", WORD, "--keyword", "--cwd", self.S1)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertIn(WORD, r.stdout)
        self.no_folder()

    def test_ac336_the_three_commands_together_leave_no_state_at_all(self):
        for args in (("map",), ("nodes", "--backfill"), ("search", WORD)):
            self.rc(*args, "--cwd", self.S1)
        self.assert_no_state(self.S1)

    def test_ac336_opt_in_makes_the_node_folder(self):
        self.ok("map", "--cwd", self.S1, extra={"HANDOFF_INDEX_SCRATCH": "1"})
        self.assertTrue(os.path.isfile(os.path.join(self.hd, "projects", self.k, "nodes.jsonl")), self.state_names())


class Prove(ScrBase):
    def test_ac337_nightly_check_counts_only_the_real_project(self):
        sp, _ = self.transcript(self.S1, boundary=True)
        rp, _ = self.transcript(self.R1, boundary=True)
        r = subprocess.run([sys.executable, PRE, "--reconcile", "--prove", "--days", "30"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, env=self.env(None), timeout=120, cwd=self.tmp)
        self.assertNotIn("Traceback", r.stdout + r.stderr)
        self.assertIn("nodes: 1 boundaries, 1 leaves, 0 bad", r.stdout.split("\n"), r.stdout + r.stderr)
        nodes = os.path.join(self.hd, "projects", self.key(self.R1), "nodes.jsonl")
        self.assertTrue(os.path.isfile(nodes), self.state_names())
        rows = [json.loads(l) for l in open(nodes).read().split("\n") if l.strip()]
        self.assertEqual(len(rows), 1, rows)
        self.assertFalse(os.path.exists(os.path.join(self.hd, "projects", self.key(self.S1))), self.state_names())

    def test_ac337_two_scratch_kinds_are_not_counted(self):
        self.transcript(self.S1, boundary=True)
        self.transcript(self.mkdir(self.H, "work", LHB), boundary=True)
        self.transcript(self.R1, boundary=True)
        r = subprocess.run([sys.executable, PRE, "--prove", "--days", "30"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, env=self.env(None), timeout=120, cwd=self.tmp)
        self.assertIn("nodes: 1 boundaries, 1 leaves, 0 bad", r.stdout.split("\n"), r.stdout + r.stderr)
        self.assertEqual(self.names_for(self.S1), [])
        self.assertEqual(self.names_for(os.path.join(self.H, "work", LHB)), [])

    def test_ac337_opt_in_counts_the_scratch_transcript_too(self):
        self.transcript(self.S1, boundary=True)
        self.transcript(self.R1, boundary=True)
        r = subprocess.run([sys.executable, PRE, "--prove", "--days", "30"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, env=self.env(None, {"HANDOFF_INDEX_SCRATCH": "1"}),
                           timeout=120, cwd=self.tmp)
        self.assertIn("nodes: 2 boundaries, 2 leaves, 0 bad", r.stdout.split("\n"), r.stdout + r.stderr)


class Inject(ScrBase):
    def compact(self, cwd, tp, sid):
        r = self.run_pre({"session_id": sid, "cwd": cwd, "trigger": "auto", "transcript_path": tp})
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        payload = {"session_id": sid, "cwd": cwd, "hook_event_name": "SessionStart", "source": "compact",
                   "transcript_path": tp}
        r = self.run_post(payload, args=("--part", "1"))
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""

    def test_ac338_scratch_compact_start_has_no_node_line_and_no_folder(self):
        tp, fx = self.transcript(self.S1, boundary=True)
        out = self.compact(self.S1, tp, fx.sid)
        self.assertNotEqual(out, "", "the rest of the output is as before: it must not be empty")
        self.assertNotIn("- summary node:", out)
        self.assertFalse(os.path.exists(os.path.join(self.hd, "projects", self.key(self.S1))), self.state_names())

    def test_ac338_real_project_compact_start_has_the_node_line_and_the_folder(self):
        tp, fx = self.transcript(self.R1, boundary=True)
        out = self.compact(self.R1, tp, fx.sid)
        self.assertTrue([l for l in out.split("\n") if l.startswith("- summary node:")], out[-600:])
        self.assertTrue(os.path.isfile(os.path.join(self.hd, "projects", self.key(self.R1), "nodes.jsonl")))

    def test_ac338_opt_in_gives_the_node_line_for_scratch(self):
        tp, fx = self.transcript(self.S1, boundary=True)
        r = self.run_pre({"session_id": fx.sid, "cwd": self.S1, "trigger": "auto", "transcript_path": tp},
                         extra={"HANDOFF_INDEX_SCRATCH": "1"})
        self.assertEqual(r.returncode, 0, r.stderr)
        payload = {"session_id": fx.sid, "cwd": self.S1, "hook_event_name": "SessionStart", "source": "compact",
                   "transcript_path": tp}
        r = self.run_post(payload, extra={"HANDOFF_INDEX_SCRATCH": "1"}, args=("--part", "1"))
        out = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("- summary node:", out)


# ---------------------------------------------------------------- AC 339-342: isolated runs and the check command
class Isolated(ScrBase):
    def test_ac339_isolated_state_folder_does_not_skip(self):
        st = os.path.join(self.SCR, "state")
        self.transcript(self.S1)
        r = self.rc("index", "--cwd", self.S1, extra={"HANDOFF_STATE_DIR": st})
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertNotIn("index skipped: scratch session",r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(st, "recall", self.key(self.S1) + ".sqlite")), self.state_names(st))

    def test_ac339_isolated_state_folder_does_not_skip_a_bench_name(self):
        st = os.path.join(self.SCR, "state")
        cwd = self.mkdir(self.SCR, "lhbench-20261118T203008-full-s1-A")
        self.transcript(cwd)
        r = self.rc("index", "--cwd", cwd, extra={"HANDOFF_STATE_DIR": st})
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertNotIn("index skipped: scratch session",r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(st, "recall", self.key(cwd) + ".sqlite")), self.state_names(st))

    def test_ac339_isolated_state_folder_under_a_real_name_under_home_still_skips(self):
        # the state folder is isolated only under a scratch root: a custom folder under $H is not
        st = self.mkdir(self.H, "mystate")
        self.transcript(self.S1)
        r = self.rc("index", "--cwd", self.S1, extra={"HANDOFF_STATE_DIR": st})
        self.assertEqual(r.stdout, self.skipped_line(self.S1) + "\n", r.stdout)
        self.assertEqual(sorted(tree(st)), [])

    def test_ac340_default_roots_temp_home_runs_are_not_skipped(self):
        cwd = self.mkdir(self.T, "plain", "folder")
        self.transcript(cwd)
        # no HANDOFF_SCRATCH_ROOTS: the roots are the defaults. TMPDIR is passed so the child sees the same temp folder.
        r = self.rc("index", "--cwd", cwd, extra={"HANDOFF_SCRATCH_ROOTS": None, "TMPDIR": tempfile.gettempdir()})
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertNotIn("index skipped: scratch session",r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(self.hd, "recall", self.key(cwd) + ".sqlite")), self.state_names())

    def test_ac340_default_roots_bench_name_under_temp_home_is_not_skipped(self):
        cwd = self.mkdir(self.H, "work", LHB)
        self.transcript(cwd)
        r = self.rc("index", "--cwd", cwd, extra={"HANDOFF_SCRATCH_ROOTS": None, "TMPDIR": tempfile.gettempdir()})
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertNotIn("index skipped: scratch session",r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(self.hd, "recall", self.key(cwd) + ".sqlite")), self.state_names())


class Check(ScrBase):
    def check(self, cwd, extra=None):
        r = self.rc("scratch-check", cwd, extra=extra)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        lines = r.stdout.split("\n")
        self.assertEqual(lines[-1], "", repr(r.stdout))
        lines = lines[:-1]
        self.assertEqual(len(lines), 3, r.stdout)
        for l, head in zip(lines, ("scratch: ", "isolated: ", "skipped: ")):
            self.assertRegex(l, r"^%s(yes|no)$" % head)
        return tuple(l.split(": ")[1] for l in lines)

    def test_ac341_scratch_cwd_not_isolated_is_skipped(self):
        self.assertEqual(self.check(self.S1), ("yes", "no", "yes"))

    def test_ac341_real_project_is_not_scratch(self):
        self.assertEqual(self.check(self.R1), ("no", "no", "no"))

    def test_ac341_bench_name_is_scratch_by_name(self):
        cwd = os.path.join(self.H, "work", "lhoo-20261118T160603-18000232-A")
        self.assertEqual(self.check(cwd), ("yes", "no", "yes"))

    def test_ac341_isolated_state_folder_is_not_skipped(self):
        self.assertEqual(self.check(self.S1, {"HANDOFF_STATE_DIR": os.path.join(self.SCR, "state")}),
                         ("yes", "yes", "no"))

    def test_ac341_opt_in_is_not_skipped_and_scratch_stays_yes(self):
        got = self.check(self.S1, {"HANDOFF_INDEX_SCRATCH": "1"})
        self.assertEqual((got[0], got[2]), ("yes", "no"))
        self.assertEqual(got[1], "no")

    def test_ac341_scratch_line_ignores_the_state_folder_and_the_opt_in(self):
        for extra in ({"HANDOFF_STATE_DIR": os.path.join(self.SCR, "state")}, {"HANDOFF_INDEX_SCRATCH": "1"}, {}):
            self.assertEqual(self.check(self.R1, extra)[0], "no")
            self.assertEqual(self.check(self.S1, extra)[0], "yes")

    def test_ac341_creates_no_file_and_no_folder(self):
        before = (tree(self.T), self.state_names())
        for cwd in (self.S1, self.R1, os.path.join(self.H, "work", "lhoo-20261118T160603-18000232-A")):
            for extra in ({}, {"HANDOFF_STATE_DIR": os.path.join(self.SCR, "state")}, {"HANDOFF_INDEX_SCRATCH": "1"}):
                self.check(cwd, extra)
        self.assertEqual((tree(self.T), self.state_names()), before)
        self.assertFalse(os.path.exists(os.path.join(self.SCR, "state")))

    def test_ac341_root_itself_and_prefix_neighbours(self):
        self.assertEqual(self.check(self.SCR)[0], "yes")  # equals the root
        self.assertEqual(self.check(self.SCR + "-other/x")[0], "no")  # starts with the root but not root + "/"
        self.assertEqual(self.check(self.SCR + "x")[0], "no")

    def test_ac341_several_roots_and_a_path_that_need_not_exist(self):
        a, b = os.path.join(self.T, "ra"), os.path.join(self.T, "rb")
        extra = {"HANDOFF_SCRATCH_ROOTS": a + ":" + b}
        self.assertEqual(self.check(os.path.join(a, "no", "such"), extra)[0], "yes")
        self.assertEqual(self.check(os.path.join(b, "x"), extra)[0], "yes")
        self.assertEqual(self.check(os.path.join(self.SCR, "p1"), extra)[0], "no")  # the explicit list replaces the rest

    def test_ac341_paths_are_compared_after_realpath(self):
        link = os.path.join(self.T, "lnk")
        os.symlink(self.SCR, link)
        self.assertEqual(self.check(os.path.join(link, "p1"))[0], "yes")
        out = os.path.join(self.SCR, "out")
        os.symlink(self.R1, out)  # inside the scratch root, but the real place is a project
        self.assertEqual(self.check(out)[0], "no")

    def test_ac341_the_project_root_decides_skipped(self):
        root = self.mkdir(self.H, "work", LHB)
        git(root, "init", "-q")
        sub = self.mkdir(root, "sub")
        self.assertEqual(self.check(sub)[2], "yes")
        root2 = self.mkdir(self.H, "projg")
        git(root2, "init", "-q")
        self.assertEqual(self.check(self.mkdir(root2, "sub"))[2], "no")

    def test_ac342_default_roots_for_paths_that_need_not_exist(self):
        extra = {"HANDOFF_SCRATCH_ROOTS": None, "TMPDIR": None}
        for p in ("/tmp/x", "/private/tmp/claude-501/a/b", "/var/folders/zz/T/foo", "/private/var/folders/zz/T/foo"):
            got = self.check(p, extra)
            self.assertEqual(got[0], "yes", p)
        for p in ("/Users/someone/CodeBase/proj", "/opt/tmp-like/proj"):
            self.assertEqual(self.check(p, extra)[0], "no", p)

    def test_ac342_a_folder_under_tmpdir_is_scratch(self):
        extra = {"HANDOFF_SCRATCH_ROOTS": None, "TMPDIR": "/opt/lhtmp-f93-nonexistent"}
        self.assertEqual(self.check("/opt/lhtmp-f93-nonexistent/x/y", extra)[0], "yes")
        self.assertEqual(self.check("/opt/lhtmp-f93-nonexistent-b/x", extra)[0], "no")

    def test_ac342_an_empty_variable_means_the_default_roots(self):
        self.assertEqual(self.check("/tmp/x", {"HANDOFF_SCRATCH_ROOTS": ""})[0], "yes")
        self.assertEqual(self.check("/Users/someone/CodeBase/proj", {"HANDOFF_SCRATCH_ROOTS": ""})[0], "no")

    def test_ac342_an_explicit_variable_replaces_the_default_roots(self):
        self.assertEqual(self.check("/tmp/x")[0], "no")
        self.assertEqual(self.check("/private/var/folders/zz/T/foo")[0], "no")


# ---------------------------------------------------------------- AC 343-349: clean-scratch
class CleanBase(ScrBase):
    NAMES_P = ["real-a", "s-a", "s-b", "s-c", "s-d", "s-e", "s-f"]
    MOVE_P = ["s-a", "s-b", "s-c"]
    MOVE_R = ["i-a", "i-b"]

    def gen(self, name, cwd, backfill=True, index=True, folder=None):
        """Make real product files for `cwd` in a separate isolated state folder; return its path."""
        st = os.path.join(self.SCR, "gen-" + name)
        extra = {"HANDOFF_STATE_DIR": st, "HANDOFF_INDEX_SCRATCH": "1"}
        if backfill:
            self.ok("nodes", "--backfill", "--cwd", cwd, extra=extra)
        if index:
            self.ok("index", "--cwd", cwd, extra=extra)
        return st

    def take_project(self, gen_state, cwd, dest):
        src = os.path.join(gen_state, "projects", self.key(cwd))
        self.assertTrue(os.path.isfile(os.path.join(src, "nodes.jsonl")), "fixture: no nodes.jsonl for %s" % cwd)
        self.assertTrue(os.path.isfile(os.path.join(src, "nodes.state.json")), "fixture: no nodes.state.json for %s" % cwd)
        shutil.copytree(src, dest)
        lock = os.path.join(dest, "nodes.lock")
        if not os.path.exists(lock):
            open(lock, "w").close()

    def take_index(self, gen_state, cwd, dest_base, tpath):
        """Copy the product's own index file (tables as open_db makes them). With no embedding backend the index run
        writes no `files` row, so the test adds the row of the transcript: table `files`, column `path` (F93.d)."""
        src = os.path.join(gen_state, "recall", self.key(cwd) + ".sqlite")
        self.assertTrue(os.path.isfile(src), "fixture: no index for %s" % cwd)
        a = sqlite3.connect(src)
        b = sqlite3.connect(dest_base + ".sqlite")
        try:
            a.backup(b)
            if b.execute("select count(*) from files where path = ?", (tpath,)).fetchone()[0] == 0:
                b.execute("insert into files(sid, path, off, lines, msgs) values (?, ?, 0, 0, 0)",
                          (os.path.basename(tpath)[:-6], tpath))
            b.commit()
        finally:
            a.close()
            b.close()
        open(dest_base + ".lock", "w").close()

    def build(self, hd=None):
        """The fixture of AC 343 in state folder `hd`. Returns {name: transcript path}."""
        hd = hd or self.hd
        proj, rec = os.path.join(hd, "projects"), os.path.join(hd, "recall")
        os.makedirs(proj)
        os.makedirs(rec)
        ca, cb, cd, ce, cf = (self.mkdir(self.SCR, n) for n in ("ca", "cb", "cd", "ce", "cf"))
        cc = self.mkdir(self.H, "work", "lhbench-20261118T203008-full-s1-A")
        self.tp = {}
        self.tp["a"], _ = self.transcript(ca, boundary=True)
        self.tp["b"], _ = self.transcript(cb, boundary=True)
        self.tp["c"], _ = self.transcript(cc, boundary=True)
        self.tp["real"], _ = self.transcript(self.R1, boundary=True)
        self.tp["d"], _ = self.transcript(cd, boundary=True)
        self.tp["e1"], _ = self.transcript(ce, boundary=True)
        self.tp["e2"], _ = self.transcript(self.R1, boundary=True, folder=ce)  # same Claude folder, another first cwd
        self.tp["f"], _ = self.transcript(cf, boundary=True)
        for name, cwd in (("a", ca), ("b", cb), ("c", cc), ("d", cd), ("f", cf)):
            self.take_project(self.gen(name, cwd, index=name in ("a", "b")), cwd, os.path.join(proj, "s-" + name))
        self.take_index(os.path.join(self.SCR, "gen-a"), ca, os.path.join(rec, "i-a"), self.tp["a"])
        self.take_index(os.path.join(self.SCR, "gen-b"), cb, os.path.join(rec, "i-b"), self.tp["b"])
        # s-d: scratch cwd, but it holds decisions.md
        with open(os.path.join(proj, "s-d", "decisions.md"), "w") as f:
            f.write("- D1 [2026-11-29] [rule] keep this | why: test\n")
        # s-f: only nodes.jsonl, no state file (no cwd evidence)
        os.remove(os.path.join(proj, "s-f", "nodes.state.json"))
        os.remove(os.path.join(proj, "s-f", "nodes.lock"))
        # real-a and the real index
        st = self.gen("real", self.R1)
        self.take_project(st, self.R1, os.path.join(proj, "real-a"))
        self.take_index(st, self.R1, os.path.join(rec, "i-real"), self.tp["real"])
        # s-e: mixed. The state file is a JSON object keyed by transcript path (F93.d): add the key of a transcript
        # whose first cwd is the real project, with the same value as the scratch one.
        st = self.gen("e", ce, index=False)
        self.take_project(st, ce, os.path.join(proj, "s-e"))
        sp = os.path.join(proj, "s-e", "nodes.state.json")
        with open(sp) as f:
            state = json.load(f)
        self.assertIn(self.tp["e1"], state, "fixture: the state of s-e does not name the scratch transcript")
        state[self.tp["e2"]] = dict(state[self.tp["e1"]])
        with open(sp, "w") as f:
            json.dump(state, f)
        # the generated state folders are fixture parts under $T/scr, outside $H
        return self.tp

    def clean(self, *args, extra=None, timeout=90):
        return self.rc("clean-scratch", *args, extra=extra, timeout=timeout)

    def lines(self, r):
        return r.stdout.rstrip("\n").split("\n") if r.stdout.strip() else []

    def trash(self):
        return os.path.join(self.H, ".Trash")

    def expect_lines(self, verb, target, kept_extra=()):
        """The full output of AC 343/344 (verb `move` or `would move`)."""
        mv = "would move" if verb == "would" else "move"
        out = [
            "kept projects/real-a: real project",
            "%s projects/s-a" % mv, "%s projects/s-b" % mv, "%s projects/s-c" % mv,
            "kept projects/s-d: holds files other than nodes.*",
            "kept projects/s-e: mixed cwds",
            "kept projects/s-f: no cwd evidence",
            "%s recall/i-a" % mv, "%s recall/i-b" % mv,
            "kept recall/i-real: real project",
        ]
        return out

    def target_dir(self):
        d = self.trash()
        self.assertTrue(os.path.isdir(d), "no .Trash folder")
        kids = sorted(os.listdir(d))
        self.assertEqual(len(kids), 1, kids)
        self.assertRegex(kids[0], r"^lh-scratch-\d{8}$")
        today = time.strftime("%Y%m%d", time.gmtime())
        yesterday = time.strftime("%Y%m%d", time.gmtime(time.time() - 86400))
        self.assertIn(kids[0][len("lh-scratch-"):], (today, yesterday, time.strftime("%Y%m%d", time.gmtime(time.time() + 3600))))
        return os.path.join(d, kids[0])


class CleanDry(CleanBase):
    def test_ac343_dry_run_lists_and_changes_nothing(self):
        self.build()
        before = tree(self.H)
        r = self.clean("--dry-run")
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        ls = self.lines(r)
        want = self.expect_lines("would", None)
        self.assertEqual(ls[:-1], want, r.stdout)
        self.assertRegex(ls[-1], r"^clean-scratch: 3 project folders and 2 recall indexes would move to %s/\.Trash/lh-scratch-\d{8}; 5 kept$"
                         % re.escape(self.H))
        self.assertEqual(tree(self.H), before)
        self.assertFalse(os.path.exists(self.trash()))

    def test_ac343_dry_run_with_a_target_does_not_create_it(self):
        self.build()
        out = os.path.join(self.T, "out")
        r = self.clean("--dry-run", "--to", out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.lines(r)[-1], "clean-scratch: 3 project folders and 2 recall indexes would move to %s; 5 kept" % out)
        self.assertFalse(os.path.exists(out))

    def test_ac343_a_missing_transcript_with_the_env_set_has_no_name_fallback(self):
        # with HANDOFF_SCRATCH_ROOTS set, the folder name does not count: a gone file gives no cwd evidence
        self.build()
        os.remove(self.tp["a"])
        r = self.clean("--dry-run")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("kept projects/s-a: no cwd evidence", r.stdout.split("\n"), r.stdout)
        self.assertIn("kept recall/i-a: no cwd evidence", r.stdout.split("\n"), r.stdout)


class CleanRun(CleanBase):
    def run_clean(self, *args, extra=None):
        self.build()
        self.before_state = tree(self.hd)
        self.before_home = tree(self.H)
        r = self.clean(*args, extra=extra)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return r

    def check_moved(self, target):
        for n in self.MOVE_P:
            self.assertFalse(os.path.exists(os.path.join(self.hd, "projects", n)), n)
        for n in self.MOVE_R:
            for ext in (".sqlite", ".lock"):
                self.assertFalse(os.path.exists(os.path.join(self.hd, "recall", n + ext)), n + ext)
        # bytes equal
        after, moved = tree(self.hd), tree(target)
        for rel, info in self.before_state.items():
            parts = rel.split(os.sep)
            if len(parts) >= 2 and ((parts[0] == "projects" and parts[1] in self.MOVE_P) or
                                    (parts[0] == "recall" and re.sub(r"\.(sqlite|lock)$", "", parts[1]) in self.MOVE_R)):
                self.assertEqual(moved.get(rel), info, "moved item differs: " + rel)
            else:
                self.assertEqual(after.get(rel), info, "kept item changed: " + rel)

    def test_ac344_moves_scratch_items_to_the_trash_folder(self):
        r = self.run_clean()
        ls = self.lines(r)
        self.assertEqual(ls[:-1], self.expect_lines("do", None), r.stdout)
        target = self.target_dir()
        self.assertRegex(ls[-1], r"^clean-scratch: 3 project folders and 2 recall indexes moved to %s/\.Trash/lh-scratch-\d{8}; 5 kept$"
                         % re.escape(self.H))
        self.assertEqual(os.path.dirname(target), self.trash())
        self.check_moved(target)

    def test_ac344_the_item_layout_in_the_target(self):
        self.run_clean()
        target = self.target_dir()
        self.assertEqual(sorted(os.listdir(os.path.join(target, "projects"))), self.MOVE_P)
        self.assertEqual(sorted(os.listdir(os.path.join(target, "recall"))), ["i-a.lock", "i-a.sqlite", "i-b.lock", "i-b.sqlite"])
        for n in self.MOVE_P:
            self.assertEqual(sorted(os.listdir(os.path.join(target, "projects", n))),
                             ["nodes.jsonl", "nodes.lock", "nodes.state.json"])

    def test_ac344_nothing_is_deleted(self):
        self.run_clean()
        count = lambda t: len([k for k, v in t.items() if v[0] == "f"])
        self.assertEqual(count(tree(self.H)), count(self.before_home))

    def test_ac344_kept_items_keep_their_bytes_and_the_transcripts_stay(self):
        self.run_clean()
        for n in ("real-a", "s-d", "s-e", "s-f"):
            self.assertTrue(os.path.isdir(os.path.join(self.hd, "projects", n)), n)
        self.assertEqual(sorted(os.listdir(os.path.join(self.hd, "recall"))), ["i-real.lock", "i-real.sqlite"])
        for p in self.tp.values():
            self.assertTrue(os.path.isfile(p), p)

    def test_ac345_second_run_moves_nothing_and_makes_no_new_folder(self):
        self.run_clean()
        target = self.target_dir()
        listing = sorted(os.listdir(self.trash()))
        snap = tree(self.H)
        r = self.clean()
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertEqual([l for l in self.lines(r) if l.startswith("move ")], [], r.stdout)
        self.assertIn("0 project folders and 0 recall indexes moved", self.lines(r)[-1])
        self.assertTrue(self.lines(r)[-1].endswith("; 5 kept"), self.lines(r)[-1])
        self.assertEqual(sorted(os.listdir(self.trash())), listing)
        self.assertEqual(tree(self.H), snap)

    def test_ac346_a_name_collision_gets_a_numbered_suffix(self):
        self.run_clean()
        target = self.target_dir()
        first = tree(os.path.join(target, "projects", "s-a"))
        cg = self.mkdir(self.SCR, "cg")
        self.transcript(cg, word="OTHERWORD", boundary=True)
        gst = self.gen("g", cg, index=False)
        self.take_project(gst, cg, os.path.join(self.hd, "projects", "s-a"))
        newbytes = tree(os.path.join(self.hd, "projects", "s-a"))
        self.assertNotEqual(newbytes, first, "fixture: the new s-a must differ from the first one")
        r = self.clean()
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertIn("move projects/s-a", self.lines(r), r.stdout)
        self.assertEqual(tree(os.path.join(target, "projects", "s-a")), first, "the first s-a in the target changed")
        self.assertEqual(tree(os.path.join(target, "projects", "s-a.1")), newbytes)
        self.assertFalse(os.path.exists(os.path.join(self.hd, "projects", "s-a")))
        self.assertTrue(self.lines(r)[-1].startswith("clean-scratch: 1 project folders and 0 recall indexes moved to "), r.stdout)

    def test_ac346_a_second_collision_gets_dot_2(self):
        self.run_clean()
        target = self.target_dir()
        for k in range(2):
            c = self.mkdir(self.SCR, "ch%d" % k)
            self.transcript(c, word="WORD%d" % k, boundary=True)
            self.take_project(self.gen("h%d" % k, c, index=False), c, os.path.join(self.hd, "projects", "s-a"))
            r = self.clean()
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(n for n in os.listdir(os.path.join(target, "projects")) if n.startswith("s-a")),
                         ["s-a", "s-a.1", "s-a.2"])

    def test_ac347_to_puts_items_under_the_given_folder(self):
        self.build()
        out = os.path.join(self.T, "out")
        before = tree(self.hd)
        r = self.clean("--to", out)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertEqual(sorted(os.listdir(os.path.join(out, "projects"))), self.MOVE_P)
        self.assertEqual(sorted(os.listdir(os.path.join(out, "recall"))), ["i-a.lock", "i-a.sqlite", "i-b.lock", "i-b.sqlite"])
        self.assertEqual(self.lines(r)[-1], "clean-scratch: 3 project folders and 2 recall indexes moved to %s; 5 kept" % out)
        self.assertFalse(os.path.exists(self.trash()))
        for rel, info in before.items():
            if not rel.startswith(("projects/s-a", "projects/s-b", "projects/s-c", "recall/i-a", "recall/i-b")):
                self.assertEqual(tree(self.hd).get(rel), info, rel)

    def test_ac347_to_a_file_fails_with_exit_1_and_changes_nothing(self):
        self.build()
        target = os.path.join(self.T, "afile")
        with open(target, "w") as f:
            f.write("not a folder")
        before = tree(self.hd)
        r = self.clean("--to", target)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertRegex(r.stdout + r.stderr, r"clean-scratch: cannot (move|create)")
        self.assertEqual(tree(self.hd), before)
        self.assertEqual(open(target).read(), "not a folder")

    def test_ac348_a_scratch_folder_with_a_held_lock_is_busy(self):
        self.build()
        lock = os.path.join(self.hd, "projects", "s-b", "nodes.lock")
        code = ("import fcntl, sys, time\nf = open(sys.argv[1], 'a+')\nfcntl.flock(f, fcntl.LOCK_EX)\n"
                "print('held', flush=True)\ntime.sleep(60)\n")
        p = subprocess.Popen([sys.executable, "-c", code, lock], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.kill(), p.wait(), p.stdout.close()))
        self.assertEqual(p.stdout.readline().strip(), "held")
        r = self.clean()
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        ls = self.lines(r)
        self.assertIn("kept projects/s-b: busy", ls, r.stdout)
        self.assertNotIn("move projects/s-b", ls)
        self.assertIn("move projects/s-a", ls)
        self.assertIn("move projects/s-c", ls)
        self.assertTrue(os.path.isdir(os.path.join(self.hd, "projects", "s-b")))
        self.assertEqual(sorted(os.listdir(os.path.join(self.hd, "projects", "s-b"))), ["nodes.jsonl", "nodes.lock", "nodes.state.json"])
        self.assertTrue(ls[-1].startswith("clean-scratch: 2 project folders and 2 recall indexes moved to "), ls[-1])
        self.assertTrue(ls[-1].endswith("; 6 kept"), ls[-1])

    def test_ac349_opt_in_does_not_change_what_moves(self):
        r = self.run_clean(extra={"HANDOFF_INDEX_SCRATCH": "1"})
        self.assertEqual(self.lines(r)[:-1], self.expect_lines("do", None), r.stdout)
        self.check_moved(self.target_dir())


class CleanIsolated(CleanBase):
    def test_ac349_isolated_state_folder_does_nothing(self):
        st = os.path.join(self.SCR, "state")
        self.build(hd=st)
        before = (tree(st), tree(self.H))
        r = self.clean(extra={"HANDOFF_STATE_DIR": st})
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertEqual(r.stdout, "clean-scratch: state folder is under a scratch root; nothing done\n")
        self.assertEqual((tree(st), tree(self.H)), before)
        self.assertFalse(os.path.exists(self.trash()))

    def test_ac349_isolated_state_folder_does_nothing_for_the_dry_run_too(self):
        st = os.path.join(self.SCR, "state")
        self.build(hd=st)
        before = tree(st)
        r = self.clean("--dry-run", extra={"HANDOFF_STATE_DIR": st})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "clean-scratch: state folder is under a scratch root; nothing done\n")
        self.assertEqual(tree(st), before)


# ---------------------------------------------------------------- AC 358: the mutation list
class MutationList(unittest.TestCase):
    def test_ac358_list_prints_20_or_more_faults_and_every_diff_applies(self):
        run = os.path.join(REPO, "tools", "mutation", "run.sh")
        self.assertTrue(os.path.isfile(run), run)
        r = subprocess.run(["bash", run, "--list"], capture_output=True, text=True, cwd=REPO, timeout=60,
                           stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rows = [l for l in r.stdout.split("\n") if re.match(r"^M\d+\b", l)]
        self.assertGreaterEqual(len(rows), 20, r.stdout)
        faults = os.path.join(REPO, "tools", "mutation", "faults")
        for l in rows:
            fid = l.split()[0]
            diff = os.path.join(faults, fid + ".diff")
            self.assertTrue(os.path.isfile(diff), diff)
            c = subprocess.run(["git", "apply", "--check", diff], cwd=REPO, capture_output=True, text=True, timeout=30)
            self.assertEqual(c.returncode, 0, "%s does not apply: %s" % (fid, c.stderr))


if __name__ == "__main__":
    unittest.main()
