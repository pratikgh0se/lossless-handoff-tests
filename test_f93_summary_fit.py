"""F93.e Summary fit: keep `## Exact next step`, shorten the other sections first. ACs 350-357 of docs/spec.md.
Code-blind: written from the F93 text only. Black-box: the hook runs like the F38 tests (temp HOME, `claude` shim that
prints the text of the test, summary enabled, HANDOFF_LEDGER=0).

Fixtures. A section is a heading line `## <name>`, a newline, and filler with no spaces. Its length is the length of the
whole text from `##` to its last char. Sections are joined with a blank line. The summary text in latest.md is the text
between the line `## Fresh summary at compaction (...)` and the next line that is a facts heading, a cut note or
`Full transcript:`.

`model_fit` below is a plain restatement of the F93.e rule, used to compute the expected text. It is checked against the
literal numbers of the spec (722 and 688) inside the tests. No size depends on the temp path: the file-cap fixture finds
its size by running the hook (bisection on the length of a nonexistent cwd, which lands in the never-cut header).
"""
import re, shutil, unittest

from helpers import *
import test_f38_fresh_summary as f38

NAMES = ["Goal", "Parallel work running", "Decisions and why", "Done", "In progress", "Dead ends", "Exact next step"]
FILL = {"Goal": "g", "Parallel work running": "p", "Decisions and why": "c", "Done": "o", "In progress": "i",
        "Dead ends": "e", "Exact next step": "k"}
K = "Exact next step"
NOTE = "Cut to fit the size limit: "
STOPS = set(EIGHT) | {FACTS_H, AGENT_H}


def section(name, n, fill=None, head=None):
    h = "## %s\n" % (head or name)
    assert n > len(h), (name, n)
    return h + (fill or FILL.get(name, "x")) * (n - len(h))


def text_of(lens, order=NAMES, **kw):
    """The shim text: sections in `order`, `lens[name]` chars each, joined by a blank line."""
    return "\n\n".join(section(n, lens[n], **kw) for n in order)


def summary_of(t):
    """The summary text of a latest.md, stripped; None when the section is absent."""
    lines = t.split("\n")
    if SUMMARY_H not in lines:
        return None
    out = []
    for l in lines[lines.index(SUMMARY_H) + 1:]:
        if l in STOPS or l.startswith("Full transcript: ") or l.startswith(NOTE):
            break
        out.append(l)
    return "\n".join(out).strip()


def split_sections(text):
    secs, cur = [], []
    for l in text.split("\n"):
        if l.startswith("## ") and cur:
            secs.append("\n".join(cur).strip())
            cur = []
        cur.append(l)
    secs.append("\n".join(cur).strip())
    return [s for s in secs if s != "" or len(secs) == 1]


def model_fit(text, limit):
    text = text.strip()
    if len(text) <= limit:
        return text
    secs = split_sections(text)
    ki = [i for i, s in enumerate(secs) if s.split("\n")[0].strip() == "## " + K]
    if not ki or limit < 1200:
        return text[:limit - 3] + "..."
    k = secs[ki[0]]
    if len(k) > 1000:
        k = k[:997] + "..."
    b = limit - len(k) - 2 * (len(secs) - 1)
    others = [s for i, s in enumerate(secs) if i != ki[0]]
    big = max(len(s) for s in others)
    L = 60
    for cand in range(big, 59, -1):
        if sum(min(len(s), cand) for s in others) <= b:
            L = cand
            break
    out = []
    for i, s in enumerate(secs):
        if i == ki[0]:
            out.append(k)
        elif len(s) > L:
            out.append(s[:L - 3].rstrip() + "...")
        else:
            out.append(s)
    return "\n\n".join(out)


L351 = {"Goal": 1500, "Parallel work running": 1000, "Decisions and why": 1000, "Done": 800, "In progress": 300,
        "Dead ends": 200, K: 600}
L352 = {"Goal": 1200, "Parallel work running": 600, "Decisions and why": 600, "Done": 600, "In progress": 300,
        "Dead ends": 200, K: 1500}


def by_name(s):
    """{heading name: section text} of a summary text, in order (list of pairs)."""
    return [(x.split("\n")[0][3:], x) for x in split_sections(s)]


class FitBase(HookCase):
    LEDGER_ENV = "0"

    def setUp(self):
        super().setUp()
        self.write_transcript([user("please do the thing"), asst("done")])
        self.install_shim(out="")

    def go(self, out, cwd=None, extra=None):
        self.set_shim("summary", out=out)
        r = self.run_pre(self.payload(cwd=cwd), fallback=None, extra=extra)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        return self.latest()

    def fit_run(self, text):
        t = self.go(text)
        self.assertTrue(self.shim_invoked(), "fixture: the summary model was not called")
        s = summary_of(t)
        self.assertIsNotNone(s, t[:600])
        return t, s


# ---------------------------------------------------------------- AC 350: within the cap
class Within(FitBase):
    def test_ac350_text_within_4000_is_kept_byte_for_byte(self):
        lens = {"Goal": 1000, "Parallel work running": 800, "Decisions and why": 700, "Done": 600, "In progress": 400,
                "Dead ends": 200, K: 188}
        txt = text_of(lens)
        self.assertEqual((len(txt), len(txt.split("\n\n"))), (3900, 7))
        t, s = self.fit_run(txt)
        self.assertEqual(s, txt)
        self.assertEqual([n for n, _ in by_name(s)], NAMES)

    def test_ac350_the_shim_text_is_stripped(self):
        lens = {"Goal": 1000, "Parallel work running": 800, "Decisions and why": 700, "Done": 600, "In progress": 400,
                "Dead ends": 200, K: 188}
        txt = text_of(lens)
        t, s = self.fit_run("\n\n  " + txt + "\n\n\n")
        self.assertEqual(s, txt)

    def test_ac350_exactly_4000_is_kept_whole(self):
        lens = {"Goal": 1088 + 100, "Parallel work running": 600, "Decisions and why": 600, "Done": 500,
                "In progress": 300, "Dead ends": 200, K: 600}
        txt = text_of(lens)
        self.assertEqual(len(txt), 4000, len(txt))
        t, s = self.fit_run(txt)
        self.assertEqual(s, txt)


# ---------------------------------------------------------------- AC 351-354: the fit
class Fit(FitBase):
    def test_ac351_long_sections_are_cut_to_722_and_the_short_ones_stay(self):
        txt = text_of(L351)
        self.assertEqual(len(txt), 5412)
        t, s = self.fit_run(txt)
        self.assertEqual(len(s), 4000)
        parts = by_name(s)
        self.assertEqual([n for n, _ in parts], NAMES)
        orig = dict(by_name(txt))
        got = dict(parts)
        for n in ("Goal", "Parallel work running", "Decisions and why", "Done"):
            self.assertEqual(len(got[n]), 722, n)
            self.assertTrue(got[n].endswith("..."), n)
            self.assertEqual(got[n], orig[n][:719] + "...", n)
        for n in ("In progress", "Dead ends", K):
            self.assertEqual(got[n], orig[n], n)
        self.assertEqual(s, model_fit(txt, 4000))
        self.assertLessEqual(len(t), CAP)

    def test_ac351_sections_are_joined_by_one_blank_line(self):
        t, s = self.fit_run(text_of(L351))
        self.assertEqual(len(s.split("\n\n")), 7)
        self.assertNotIn("\n\n\n", s)

    def test_ac351_one_char_over_the_limit_is_already_fitted(self):
        # 4001 chars: only the longest section is shortened, by 1 char of room per char over the limit (plus the dots)
        lens = {"Goal": 1189, "Parallel work running": 600, "Decisions and why": 600, "Done": 600,
                "In progress": 300, "Dead ends": 200, K: 500}
        txt = text_of(lens)
        self.assertEqual(len(txt), 4001, len(txt))
        t, s = self.fit_run(txt)
        self.assertEqual(s, model_fit(txt, 4000))
        self.assertLessEqual(len(s), 4000)
        self.assertTrue(dict(by_name(s))["Goal"].endswith("..."))
        for n in NAMES[1:]:
            self.assertEqual(dict(by_name(s))[n], dict(by_name(txt))[n], n)

    def test_ac352_a_long_exact_next_step_is_cut_to_1000_and_the_others_shrink(self):
        txt = text_of(L352)
        t, s = self.fit_run(txt)
        self.assertEqual(len(s), 4000)
        orig, got = dict(by_name(txt)), dict(by_name(s))
        self.assertEqual(got[K], orig[K][:997] + "...")
        self.assertEqual(len(got[K]), 1000)
        self.assertEqual(len(got["Goal"]), 688)
        self.assertTrue(got["Goal"].endswith("..."))
        self.assertEqual(got["Goal"], orig["Goal"][:685] + "...")
        for n in ("Parallel work running", "Decisions and why", "Done", "In progress", "Dead ends"):
            self.assertEqual(got[n], orig[n], n)
        self.assertEqual(s, model_fit(txt, 4000))

    def test_ac352_exactly_1000_is_kept_and_1001_is_cut(self):
        base = {"Goal": 1500, "Parallel work running": 1000, "Decisions and why": 1000, "Done": 800,
                "In progress": 300, "Dead ends": 200}
        for kl, cut in ((1000, False), (1001, True)):
            txt = text_of(dict(base, **{K: kl}))
            t, s = self.fit_run(txt)
            got = dict(by_name(s))[K]
            orig = dict(by_name(txt))[K]
            self.assertEqual(got, orig[:997] + "..." if cut else orig, kl)
            self.assertEqual(len(got), 1000, kl)
            self.assertEqual(s, model_fit(txt, 4000), kl)

    def test_ac353_without_the_heading_the_old_tail_cut_applies(self):
        lens = {"Goal": 1300, "Parallel work running": 1000, "Decisions and why": 900, "Done": 800,
                "In progress": 600, "Dead ends": 390}
        txt = text_of(lens, order=NAMES[:6])
        self.assertEqual(len(txt), 5000, len(txt))
        t, s = self.fit_run(txt)
        self.assertEqual(s, txt.strip()[:3997] + "...")
        self.assertEqual(len(s), 4000)

    def test_ac353_a_look_alike_heading_is_not_the_exact_next_step(self):
        for head in ("Exact next steps", "Exact next step now", "Exact next"):
            lens = dict(L351)
            txt = "\n\n".join(section(n, lens[n], head=(head if n == K else None)) for n in NAMES)
            t, s = self.fit_run(txt)
            self.assertEqual(s, txt[:3997] + "...", head)

    def test_ac354_exact_next_step_as_the_first_section(self):
        order = [K] + NAMES[:6]
        lens = dict(L351)
        txt = text_of(lens, order=order)
        self.assertEqual(len(txt), 5412)
        t, s = self.fit_run(txt)
        self.assertEqual(len(s), 4000)
        parts = by_name(s)
        self.assertEqual([n for n, _ in parts], order)
        orig, got = dict(by_name(txt)), dict(parts)
        self.assertEqual(got[K], orig[K])
        self.assertTrue(s.startswith(orig[K] + "\n\n"))
        for n in ("Goal", "Parallel work running", "Decisions and why", "Done"):
            self.assertEqual(len(got[n]), 722, n)
            self.assertEqual(got[n], orig[n][:719] + "...", n)
        for n in ("In progress", "Dead ends"):
            self.assertEqual(got[n], orig[n], n)
        self.assertEqual(s, model_fit(txt, 4000))

    def test_ac351_text_before_the_first_heading_is_a_section_too(self):
        pre = "intro" + "z" * 495
        txt = pre + "\n\n" + text_of(L351)
        t, s = self.fit_run(txt)
        self.assertEqual(s, model_fit(txt, 4000))
        self.assertLessEqual(len(s), 4000)
        self.assertTrue(s.startswith("intro"))
        self.assertEqual(dict(by_name(s))[K], dict(by_name(txt))[K])

    def test_ac351_the_other_sections_keep_their_order_with_an_extra_section(self):
        order = ["Goal", "Notes", "Parallel work running", "Decisions and why", "Done", "In progress", "Dead ends", K]
        lens = dict(L351, Notes=900)
        txt = text_of(lens, order=order)
        t, s = self.fit_run(txt)
        self.assertEqual([n for n, _ in by_name(s)], order)
        self.assertEqual(s, model_fit(txt, 4000))


# ---------------------------------------------------------------- AC 355: redaction first, then fit
class Redaction(FitBase):
    def test_ac355_secret_in_the_exact_next_step_is_masked_and_the_fit_follows_the_masked_text(self):
        key = "sk-ant-api03-" + "FAKE" * 10
        head = "## %s\n" % K
        body = "run the deploy with " + key + " as the token now "
        k = head + body + "k" * (600 - len(head) - len(body))
        sections = [section(n, L351[n]) for n in NAMES[:6]] + [k]
        txt = "\n\n".join(sections)
        t, s = self.fit_run(txt)
        self.assertNotIn(key, t)
        self.assertNotIn("FAKEFAKE", t)
        got = dict(by_name(s))
        self.assertIn(K, got)
        k_masked = got[K]
        self.assertNotEqual(k_masked, k, "the key was not masked")
        self.assertTrue(k_masked.startswith(head + "run the deploy with "), k_masked[:80])
        self.assertTrue(k_masked.endswith("k" * 20))
        self.assertLessEqual(len(k_masked), 1000)  # not cut: the mask has about the length of the key or less
        masked_text = "\n\n".join(sections[:6] + [k_masked])
        self.assertEqual(s, model_fit(masked_text, 4000))
        self.assertLessEqual(len(s), 4000)

    def test_ac355_secret_in_a_cut_section_is_masked_too(self):
        key = "sk-ant-api03-" + "FAKE" * 10
        g = "## Goal\nthe key is " + key + " keep it " + "g" * 1400
        sections = [g] + [section(n, L351[n]) for n in NAMES[1:]]
        t, s = self.fit_run("\n\n".join(sections))
        self.assertNotIn(key, t)
        self.assertNotIn("FAKEFAKE", t)
        self.assertLessEqual(len(s), 4000)
        self.assertEqual(dict(by_name(s))[K], section(K, 600))


# ---------------------------------------------------------------- AC 356: the file cap (F38.5)
class FileCap(FitBase):
    """The knob is the length of a nonexistent cwd (it lands in the never-trimmed header). `ref` runs the same fixture
    with the heading `## Exact next steps` (one char more, one filler char less), so the old tail-cut rule applies and
    its result length is `room`; the real run then uses the same room. No size is written as a fixed number."""
    AGENT = 2900
    LENS = {"Goal": 1088, "Parallel work running": 600, "Decisions and why": 600, "Done": 500, "In progress": 300,
            "Dead ends": 200, K: 600}

    def setUp(self):
        super().setUp()
        qs = [("Which name?", "Name", ["alpha", "beta"])]
        e = [user(("U%02d" % i) + "u" * 700) for i in range(8)]  # each cut to 600 in the section
        e += [tool("Edit", file_path="/" + ("p%02d" % i) + "d" * 100) for i in range(30)]
        e += [tool("TaskCreate", subject="s" * 150), tool("TaskCreate", subject="t" * 150)]
        e += [tool("Bash", command=("c%d" % i) + "x" * 40) for i in range(5)]
        e.append(asst("A" * 400))
        self.write_transcript(e)
        self.exact = text_of(self.LENS)
        self.ref = "\n\n".join(section(n, self.LENS[n], head=("Exact next steps" if n == K else None))
                               for n in NAMES)
        self.assertEqual((len(self.exact), len(self.ref)), (3900, 3900))
        self.cache = {}

    def run_c(self, text, c):
        shutil.rmtree(self.hd, ignore_errors=True)
        self.agent_file("L" * self.AGENT, meta={"agentWrittenAt": 1})  # a stale agent note: never cut
        t = self.go(text, cwd=("/" + "d" * c) if c else self.tmp)
        self.assertIn("L" * self.AGENT, t)
        self.assertLessEqual(len(t), CAP, c)
        return t

    def f(self, c):
        """Length of the summary text of the ref run at cwd length c (0 when the summary is absent)."""
        if c not in self.cache:
            s = summary_of(self.run_c(self.ref, c))
            self.cache[c] = 0 if s is None else len(s)
        return self.cache[c]

    def smallest(self, pred, hi=9000):
        self.assertTrue(pred(self.f(hi)), "fixture: the cwd knob cannot reach the wanted state (f(%d)=%d)" % (hi, self.f(hi)))
        lo = 0
        while lo < hi:
            m = (lo + hi) // 2
            if pred(self.f(m)):
                hi = m
            else:
                lo = m + 1
        return lo

    def test_ac356_baseline_is_a_whole_summary_and_all_facts_but_the_user_messages_are_cut_later(self):
        self.assertEqual(self.f(0), 3900)

    def test_ac356_room_between_1200_and_3900_is_fitted_and_the_exact_next_step_stays_whole(self):
        c = self.smallest(lambda n: n <= 2600)
        room = self.f(c)
        self.assertTrue(1300 <= room <= 2600, (c, room))
        t = self.run_c(self.exact, c)
        s = summary_of(t)
        self.assertIsNotNone(s)
        self.assertLessEqual(len(s), room)
        self.assertEqual(s, model_fit(self.exact, room))
        self.assertGreaterEqual(len(s), room - 8)
        self.assertEqual([n for n, _ in by_name(s)], NAMES)
        self.assertEqual(dict(by_name(s))[K], section(K, 600))
        self.assertEqual([h for h in EIGHT if h in t], [EIGHT[0]], "facts other than the user messages must all be cut")
        self.assertIs(self.health()["truncated"], True)
        self.assertIn(AGENT_H, t)

    def test_ac356_the_cut_is_by_the_room_not_by_the_own_cap(self):
        c = self.smallest(lambda n: n <= 3000)
        t = self.run_c(self.exact, c)
        room = self.f(c)
        self.assertLess(room, 3900)
        self.assertLessEqual(len(summary_of(t)), room)

    def test_ac356_room_below_1200_uses_the_old_rule(self):
        c = self.smallest(lambda n: n <= 1000)
        room = self.f(c)
        self.assertTrue(200 <= room <= 1000, (c, room))
        t = self.run_c(self.exact, c)
        s = summary_of(t)
        self.assertEqual(s, self.exact[:room - 3] + "...")
        self.assertEqual(len(s), room)
        self.assertIs(self.health()["truncated"], True)

    def test_ac356_room_just_over_200_keeps_the_summary(self):
        c = self.smallest(lambda n: n <= 230)
        room = self.f(c)
        self.assertGreaterEqual(room, 200, (c, room))
        t = self.run_c(self.exact, c)
        s = summary_of(t)
        self.assertIsNotNone(s, "room %d is 200 or more: the summary stays" % room)
        self.assertEqual(s, self.exact[:room - 3] + "...")

    def test_ac356_room_below_200_removes_the_summary_and_keeps_the_user_messages(self):
        c = self.smallest(lambda n: n == 0)
        ref_t = self.run_c(self.ref, c)
        self.assertIn(EIGHT[0], ref_t, "fixture: the user messages must still be there")
        t = self.run_c(self.exact, c)
        self.assertNotIn("## Fresh summary at compaction", t)
        self.assertNotIn(SUMMARY_FAIL, t)
        self.assertIn(EIGHT[0], t)
        self.assertEqual([h for h in EIGHT if h in t], [EIGHT[0]])
        self.assertLessEqual(len(t), CAP)
        self.assertIn(AGENT_H, t)


# ---------------------------------------------------------------- AC 357: nothing else changes
class Unchanged(FitBase):
    def test_ac357_the_health_row_has_the_same_keys(self):
        t, s = self.fit_run("X" * 3000)  # a plain text: the rule that was always there
        keys0 = set(self.health())
        shutil.rmtree(self.hd, ignore_errors=True)
        t, s = self.fit_run(text_of(L351))
        h = self.health()
        self.assertEqual(set(h), keys0)
        self.assertIs(h["truncated"], False, "the own cap of the summary does not set `truncated`")
        self.assertEqual((h["fallback"], h["summary_model"], h["status"]), ("ok", "sonnet", "reduced"))

    def test_ac357_the_own_cut_with_a_heading_does_not_set_truncated_either(self):
        t, s = self.fit_run(text_of(L352))
        self.assertIs(self.health()["truncated"], False)
        shutil.rmtree(self.hd, ignore_errors=True)
        t, s = self.fit_run("X" * 9000)
        self.assertIs(self.health()["truncated"], False)


class Argv(FitBase):
    LEDGER_ENV = None  # the F38 ACs run with the decisions list enabled; AC 82 compares the argv and the prompt there

    def test_ac357_argv_and_prompt_are_those_of_f38(self):
        self.go(text_of(L351))
        self.assertEqual(self.shim_argv(), f38.expected_argv("sonnet"))

    def test_ac357_the_prompt_still_asks_for_under_3500_chars(self):
        self.go(text_of(L351))
        self.assertIn("Keep it under 3500 chars.", self.shim_argv()[-1])


if __name__ == "__main__":
    unittest.main()
