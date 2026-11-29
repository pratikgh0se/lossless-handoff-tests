"""F92.a-b the short recall line and one long recall line for each session start (ACs 302-308), and F92.g a missing
decisions list is an empty list (ACs 325-327). Code-blind: written from the F92 text only.
Fixture: a temp HOME with the hook files copied into `~/.claude/hooks` (so the marker `.recall-rules` can be set), a git
project, and the state folder. HANDOFF_SUMMARY=0, HANDOFF_LEDGER=0 unless stated."""
import glob, json, os, re, subprocess, sys, unittest

from helpers import user, asst, PLAIN
from levers_common import (Lab, RULE_A, RULE_SENTENCE, MCP_SUFFIX, TOOL, register_mcp, additional_context,
                           write_transcript)
from test_f44_recall import slug
from test_f54_nodes import Fx
from test_f55_recall_agent import SENTENCE

SID = "f92aaaaa-0000-4000-8000-000000000001"
SHORT = ('- recall: earlier chats in this project are searchable word for word: python3 ~/.claude/hooks/recall.py '
         'search "<words or regex>". The full recall rule is injected one time at each session start, with the '
         'project decisions.')
LONG_1250 = ('- recall: earlier chats in this project are searchable word for word: python3 ~/.claude/hooks/recall.py '
             'search "<words or regex>" (same full path for: open <id> [<id> ...]; user --last 20. One call takes '
             'several patterns or several ids. Do not use cd, a loop or a shell variable). Use it before acting on '
             'anything vague here (exact commands, numbers, paths, names, the user\'s wording) and whenever the user '
             'refers to something said earlier; quote what you find instead of guessing. If recall and the decisions '
             'list disagree, the decisions list and the user\'s latest words win: recall shows history, not current '
             'rules. If a hit is a tool call that shows `-> result <id>`, open that id to see what the tool returned.')
LONG = "Do not use cd"
SENT2 = "The full recall rule is injected one time"
ENVX = {"HANDOFF_SUMMARY": "0", "HANDOFF_LEDGER": "0", "HANDOFF_HAIKU_FALLBACK": "0", "HANDOFF_COMPACT_STEER": "0"}


class Base(Lab):
    def setUp(self):
        super().setUp()
        self.tpath = os.path.join(self.home, ".claude", "projects", slug(self.proj), SID + ".jsonl")
        write_transcript(self.tpath, [user("please fix the parser"), asst("working on it")])

    def pre(self, payload_extra=None):
        pl = {"session_id": SID, "cwd": self.proj, "trigger": "auto", "transcript_path": self.tpath,
              "hook_event_name": "PreCompact"}
        pl.update(payload_extra or {})
        r = self.script("precompact-handoff.py", payload=pl, extra=ENVX)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def latest(self):
        with open(os.path.join(self.hd, SID + "-latest.md")) as f:
            return f.read()

    def recall_lines(self, text):
        return [l for l in text.split("\n") if l.startswith("- recall:")]

    # F92.b amendment: condition C needs HANDOFF_LEDGER not `0` at session start. The classes of ACs 305-308 set this to
    # True. The PreCompact run keeps HANDOFF_LEDGER=0 (no ledger merge call in the fixture).
    ledger_env_on = False

    def settings(self, content="ledger"):
        """Write the temp HOME `~/.claude/settings.json`. "ledger": a SessionStart command that holds `--ledger`;
        "no_ledger": a SessionStart command without `--ledger`; "bad_json": text that is not JSON; None: no file."""
        p = os.path.join(self.home, ".claude", "settings.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if content is None:
            if os.path.exists(p):
                os.remove(p)
            return
        if content == "bad_json":
            text = '{"hooks": {"SessionStart": [ not json'
        else:
            cmd = "python3 ~/.claude/hooks/postcompact-inject.py"
            if content == "ledger":
                cmd += " --ledger --part 1"
            else:
                cmd += " --part 1"
            text = json.dumps({"hooks": {"SessionStart": [
                {"matcher": "compact", "hooks": [{"type": "command", "command": cmd}]}]}})
        with open(p, "w") as f:
            f.write(text)

    def start(self, args=("--part", "1"), extra=None):
        pl = {"cwd": self.proj, "session_id": SID, "hook_event_name": "SessionStart", "source": "compact",
              "transcript_path": self.tpath}
        env = dict(ENVX)
        if self.ledger_env_on:
            env.pop("HANDOFF_LEDGER", None)
        env.update(extra or {})
        r = self.script("postcompact-inject.py", args, pl, extra=env)
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        return r.stdout

    def ctx(self, **kw):
        out = self.start(**kw)
        return additional_context(out) if out.strip() else ""

    def agent_file(self):
        d = os.path.join(self.home, ".claude", "agents")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "recall.md"), "w") as f:
            f.write("<!-- lossless-handoff:recall-agent -->\nrecall agent\n")


# ---------------------------------------------------------------- AC 302-304 the stored line
class Stored(Base):
    def test_ac302_main_session_handoff_holds_one_short_recall_line(self):
        self.pre()
        t = self.latest()
        self.assertEqual(self.recall_lines(t), [SHORT])
        self.assertNotIn(LONG, t)

    def test_ac302_the_short_line_is_in_the_header(self):
        self.pre()
        t = self.latest()
        head = t.split("\n\n", 1)[0]
        self.assertIn(SHORT, head.split("\n"))

    def test_ac302_a_quick_manual_trigger_also_holds_the_short_line(self):
        self.pre({"trigger": "manual"})
        t = self.latest()
        self.assertEqual(self.recall_lines(t), [SHORT])
        self.assertNotIn(LONG, t)

    def test_ac303_no_recall_py_no_recall_line(self):
        os.remove(os.path.join(self.hooks, "recall.py"))
        self.pre()
        t = self.latest()
        self.assertEqual(self.recall_lines(t), [])
        self.assertNotIn("recall.py", t)

    def test_ac304_subagent_handoff_keeps_the_long_line(self):
        aid = "a1b2c3d4e5f6a7b8"
        # F46: a subagent event carries the parent's transcript_path; the subagent's own transcript is
        # <dirname(transcript_path)>/<session_id>/subagents/agent-<agent_id>.jsonl. Without it, no handoff is written.
        write_transcript(os.path.join(os.path.dirname(self.tpath), SID, "subagents", "agent-%s.jsonl" % aid),
                         [dict(e, isSidechain=True, agentId=aid)
                          for e in (user("sub task: read the parser"), asst("reading it"))])
        self.pre({"agent_id": aid, "agent_type": "general-purpose"})
        files = glob.glob(os.path.join(self.hd, "%s-a-%s-latest.md" % (SID, aid)))
        self.assertEqual(len(files), 1, files)
        t = open(files[0]).read()
        self.assertEqual(len(self.recall_lines(t)), 1)
        self.assertIn(LONG, t)
        self.assertNotIn(SENT2, t)


# ---------------------------------------------------------------- AC 305-308 the output at session start
class Inject(Base):
    # AC 305-308 setup: the temp HOME has `~/.claude/settings.json` with a SessionStart command that holds `--ledger`,
    # and HANDOFF_LEDGER is not `0` at session start (F92.b amendment)
    ledger_env_on = True

    def setUp(self):
        super().setUp()
        self.ledger([RULE_A])
        self.marker(True)
        self.settings("ledger")
        self.pre()

    def test_ac305_part1_holds_the_short_line_and_no_long_text_no_rule_line(self):
        c = self.ctx()
        self.assertEqual(self.recall_lines(c), [SHORT])
        self.assertNotIn(LONG, c)
        self.assertNotIn(RULE_SENTENCE, c)
        self.assertNotIn("- recall rule:", c)
        self.assertNotIn(SENTENCE, c)

    def test_ac305_the_ledger_part_holds_the_long_line_once(self):
        c = self.ctx(args=("--ledger", "--part", "1"))
        self.assertEqual(c.count(LONG), 1)
        self.assertEqual(len(self.recall_lines(c)), 1)
        self.assertIn(RULE_SENTENCE, c, "the rule line stays in the ledger part")

    def test_ac305_the_session_start_has_one_long_text_in_all_parts(self):
        self.assertEqual(self.recall_lines(self.ctx()), [SHORT])
        total = 0
        for args in (("--part", "1"), ("--part", "2"), ("--part", "3"),
                     ("--ledger", "--part", "1"), ("--ledger", "--part", "2"), ("--ledger", "--part", "3")):
            out = self.start(args=args)
            total += out.count(LONG)
        self.assertEqual(total, 1)

    def test_ac305_with_the_recall_agent_and_the_mcp_server_the_handoff_part_stays_short(self):
        self.agent_file()
        register_mcp(self.home)
        c = self.ctx()
        self.assertEqual(self.recall_lines(c), [SHORT])
        self.assertNotIn(SENTENCE, c)
        self.assertNotIn(MCP_SUFFIX.strip(), c)
        self.assertNotIn(TOOL, c)
        self.assertNotIn(RULE_SENTENCE, c)
        cl = self.ctx(args=("--ledger", "--part", "1"))
        self.assertEqual(cl.count(LONG), 1)
        self.assertIn(SENTENCE, cl)
        self.assertIn(MCP_SUFFIX.strip(), cl)

    def test_ac307_node_line_is_directly_after_the_short_line(self):
        fx = Fx.standard(self.tpath, self.proj, sid=SID)
        self.assertTrue(fx.info)
        self.pre()
        lines = self.ctx().split("\n")
        i = lines.index(SHORT)
        self.assertTrue(lines[i + 1].startswith("- summary node: "), lines[i:i + 3])
        self.assertEqual(sum(1 for l in lines if l.startswith("- summary node:")), 1)
        self.assertNotIn(RULE_SENTENCE, lines)

    def test_ac308_a_stored_long_line_gives_the_output_of_hooks_1_25_0(self):
        stored = self.latest()
        self.assertIn(SHORT, stored)
        old = stored.replace(SHORT, LONG_1250)
        with open(os.path.join(self.hd, SID + "-latest.md"), "w") as f:
            f.write(old)
        want = old.rstrip("\n").replace(LONG_1250, LONG_1250 + "\n" + RULE_SENTENCE)
        c = self.ctx()
        # the fixture has no agent handoff, so hooks 1.25.0 (checked: 0.23.0 prints the same) puts the F35 degraded
        # warning first (AC 62); it is part of the old output
        degraded = "HANDOFF DEGRADED: no agent handoff. Verify the handoff against the transcript before acting.\n"
        self.assertEqual(c, degraded + PLAIN + want)

    def test_ac308_a_stored_long_line_with_a_node_line(self):
        fx = Fx.standard(self.tpath, self.proj, sid=SID)
        self.pre()
        stored = self.latest()
        with open(os.path.join(self.hd, SID + "-latest.md"), "w") as f:
            f.write(stored.replace(SHORT, LONG_1250))
        lines = self.ctx().split("\n")
        i = lines.index(LONG_1250)
        self.assertEqual(lines[i + 1], RULE_SENTENCE)
        self.assertTrue(lines[i + 2].startswith("- summary node: "), lines[i:i + 4])


class AmendedConditionC(Base):
    """AC 328-329 (F92.b amendment): condition C also needs HANDOFF_LEDGER not `0` and a SessionStart command that holds
    `--ledger` in `~/.claude/settings.json`. The setup of AC 305 holds, then one part of C is taken away. The long
    recall line must never be lost: `--part 1` holds it exactly 1 time, and not the short line or its sentence."""
    ledger_env_on = True

    def setUp(self):
        super().setUp()
        self.ledger([RULE_A])
        self.marker(True)
        self.settings("ledger")
        self.pre()

    def check_long_form(self, c):
        self.assertEqual(c.count(LONG), 1, c[:900])
        self.assertNotIn(SENT2, c)
        self.assertEqual(len(self.recall_lines(c)), 1)
        self.assertNotIn(SHORT, c)

    def test_ac305_setup_baseline_is_condition_c(self):
        c = self.ctx()
        self.assertEqual(self.recall_lines(c), [SHORT])
        self.assertNotIn(LONG, c)

    def test_ac328_handoff_ledger_zero_gives_the_long_line(self):
        self.check_long_form(self.ctx(extra={"HANDOFF_LEDGER": "0"}))

    def test_ac328_the_long_line_comes_with_the_rule_line(self):
        c = self.ctx(extra={"HANDOFF_LEDGER": "0"})
        self.assertEqual(c.count(RULE_SENTENCE), 1, "the usual addition of the long line (F68)")
        lines = c.split("\n")
        i = [k for k, l in enumerate(lines) if l.startswith("- recall:")][0]
        self.assertEqual(lines[i + 1], RULE_SENTENCE)

    def test_ac328_handoff_ledger_zero_with_agent_file_adds_the_agent_sentence(self):
        self.agent_file()
        c = self.ctx(extra={"HANDOFF_LEDGER": "0"})
        self.assertEqual(c.count(LONG), 1)
        self.assertIn(SENTENCE, c)
        self.assertNotIn(SENT2, c)

    def test_ac329_settings_without_a_ledger_command_gives_the_long_line(self):
        self.settings("no_ledger")
        self.check_long_form(self.ctx())

    def test_ac329_settings_that_is_not_valid_json_gives_the_long_line(self):
        self.settings("bad_json")
        self.check_long_form(self.ctx())

    def test_ac329_no_settings_file_gives_the_long_line(self):
        self.settings(None)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude", "settings.json")))
        self.check_long_form(self.ctx())

    def test_ac329_empty_settings_object_gives_the_long_line(self):
        with open(os.path.join(self.home, ".claude", "settings.json"), "w") as f:
            f.write("{}")
        self.check_long_form(self.ctx())

    def test_ac329_a_ledger_command_in_another_event_is_not_enough(self):
        with open(os.path.join(self.home, ".claude", "settings.json"), "w") as f:
            json.dump({"hooks": {"PreCompact": [{"hooks": [{"type": "command", "command":
                       "python3 ~/.claude/hooks/postcompact-inject.py --ledger --part 1"}]}]}}, f)
        self.check_long_form(self.ctx())


class NotConditionC(Base):
    def setUp(self):
        super().setUp()
        self.marker(False)
        self.pre()

    def test_ac306_no_list_and_rules_off_part1_holds_the_long_line_once(self):
        c = self.ctx(extra={"HANDOFF_RECALL_RULES": "0"})
        self.assertEqual(c.count(LONG), 1)
        self.assertNotIn(SENT2, c)
        self.assertEqual(len(self.recall_lines(c)), 1)
        self.assertNotIn(SHORT, c)

    def test_ac306_the_ledger_part_prints_nothing(self):
        out = self.start(args=("--ledger", "--part", "1"), extra={"HANDOFF_RECALL_RULES": "0"})
        self.assertEqual(out.strip(), "")

    def test_ac306_the_long_line_comes_with_its_usual_additions(self):
        self.agent_file()
        c = self.ctx(extra={"HANDOFF_RECALL_RULES": "0"})
        self.assertEqual(c.count(LONG), 1)
        self.assertIn(SENTENCE, c)
        self.assertNotIn(SENT2, c)


# ---------------------------------------------------------------- AC 325-327 a missing decisions list
class Missing(Base):
    def err_path(self):
        return os.path.join(self.hd, "hooks-error.jsonl")

    def err_count(self):
        p = self.err_path()
        if not os.path.exists(p):
            return 0
        with open(p) as f:
            return len([l for l in f.read().split("\n") if l.strip()])

    def check(self, *flags):
        r = self.script("postcompact-inject.py", ("--check",) + flags, raw="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout + r.stderr

    def sub(self):
        pl = {"session_id": "58585858-0000-4000-8000-000000000058", "cwd": self.proj, "prompt_id": "p-1",
              "agent_id": "a1b2c3d4e5f6a7b8", "agent_type": "general-purpose", "hook_event_name": "SubagentStart",
              "transcript_path": os.path.join(self.home, ".claude", "projects", "x", "s.jsonl")}
        r = self.script("postcompact-inject.py", ("--subagent-start",), pl, extra=ENVX)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def recall_decisions(self):
        return subprocess.run([sys.executable, os.path.join(self.hooks, "recall.py"), "decisions", "foo", "--cwd",
                               self.proj], capture_output=True, text=True, env=self.env(), cwd=self.proj, timeout=60)

    def test_ac325_no_project_folder_check_is_quiet_and_creates_nothing(self):
        self.assertFalse(os.path.exists(self.pdir))
        before = self.err_count()
        for flags in ((), ("--verbose",)):
            with self.subTest(flags):
                out = self.check(*flags)
                self.assertNotIn("decisions list:", out)
        self.assertEqual(self.err_count(), before)
        self.assertFalse(os.path.exists(self.pdir), "no reader creates projects/<key>")
        self.assertFalse(os.path.exists(os.path.join(self.pdir, "decisions.md")))

    def test_ac325_no_error_row_names_the_missing_list(self):
        self.check()
        self.check("--verbose")
        p = self.err_path()
        text = open(p).read() if os.path.exists(p) else ""
        self.assertNotIn("FileNotFoundError", text)
        self.assertNotIn("decisions.md", text)

    def test_ac326_empty_project_folder_check_is_quiet(self):
        os.makedirs(self.pdir)
        before = self.err_count()
        for flags in ((), ("--verbose",)):
            with self.subTest(flags):
                self.assertNotIn("decisions list:", self.check(*flags))
        self.assertEqual(self.err_count(), before)
        self.assertFalse(os.path.exists(os.path.join(self.pdir, "decisions.md")), "no reader creates the file")

    def test_ac326_ledger_part_one_adds_no_error_row(self):
        os.makedirs(self.pdir)
        before = self.err_count()
        out = self.start(args=("--ledger", "--part", "1"))
        self.assertNotIn("FileNotFoundError", out)
        self.assertEqual(self.err_count(), before)
        self.assertFalse(os.path.exists(os.path.join(self.pdir, "decisions.md")))

    def test_ac326_subagent_start_adds_no_error_row(self):
        os.makedirs(self.pdir)
        before = self.err_count()
        self.sub()
        self.assertEqual(self.err_count(), before)
        self.assertFalse(os.path.exists(os.path.join(self.pdir, "decisions.md")))

    def test_ac326_subagent_start_with_no_project_folder_adds_no_error_row_and_no_folder(self):
        before = self.err_count()
        self.sub()
        self.assertEqual(self.err_count(), before)
        self.assertFalse(os.path.exists(self.pdir))

    def test_ac326_recall_decisions_says_there_is_no_list(self):
        os.makedirs(self.pdir)
        before = self.err_count()
        r = self.recall_decisions()
        self.assertEqual(r.stdout.strip(), "no decisions list for %s" % self.proj, (r.stdout, r.stderr))
        self.assertEqual(self.err_count(), before)
        self.assertFalse(os.path.exists(os.path.join(self.pdir, "decisions.md")))

    def test_ac326_recall_decisions_with_no_project_folder(self):
        before = self.err_count()
        r = self.recall_decisions()
        self.assertEqual(r.stdout.strip(), "no decisions list for %s" % self.proj, (r.stdout, r.stderr))
        self.assertEqual(self.err_count(), before)
        self.assertFalse(os.path.exists(self.pdir))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can read a mode 000 file")
    def test_ac327_an_unreadable_list_is_still_logged(self):
        self.ledger([RULE_A])
        p = os.path.join(self.pdir, "decisions.md")
        os.chmod(p, 0)
        self.addCleanup(os.chmod, p, 0o600)
        before = self.err_count()
        r = self.script("postcompact-inject.py", ("--check",), raw="")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.err_count(), before + 1)


if __name__ == "__main__":
    unittest.main()
