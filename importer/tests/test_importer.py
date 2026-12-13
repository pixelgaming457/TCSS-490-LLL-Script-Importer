"""Tests for the code side of the importer. No model is called: the model's answers are
saved fixtures, so these tests show the checks catch the mistakes a model can make.

    python3 -m unittest discover importer/tests
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import import_script as imp  # noqa: E402

SAMPLES = HERE.parent / "samples"
FIX = HERE / "fixtures"
RJ_RAW = (SAMPLES / "romeo_and_juliet_messy.txt").read_text(encoding="utf-8")
RJ = json.loads((FIX / "romeo_good.json").read_text(encoding="utf-8"))


def answer(**changes):
    a = copy.deepcopy(RJ)
    a.update(changes)
    return a


class GoodAnswers(unittest.TestCase):
    def test_romeo_passes(self):
        rep, text, stats = imp.validate(RJ_RAW, RJ, "Juliet")
        self.assertTrue(rep.ok, rep.errors)
        self.assertEqual(rep.warnings, [])
        self.assertEqual(stats["your_beats"], 18)
        self.assertGreater(stats["coverage"], 0.9)

    def test_lll_sees_the_same_piece(self):
        _, text, _ = imp.validate(RJ_RAW, RJ, "Juliet")
        rows = imp.lll_parse(text)
        juliet = [r for r in rows if r["kind"] == "line" and r["speaker"] == "JULIET"]
        self.assertEqual(len(juliet), 18)
        self.assertEqual(juliet[0]["text"], "O Romeo, Romeo! wherefore art thou Romeo?")

    def test_straight_quotes_match_curly_source(self):
        a = answer()
        a["items"][3]["text"] = "And I'll no longer be a Capulet."  # source has a curly apostrophe
        rep, _, _ = imp.validate(RJ_RAW, a, "Juliet")
        self.assertTrue(rep.ok, rep.errors)

    def test_word_hyphenated_across_lines(self):
        raw = "HAMLET. O, that this too too solid flesh would melt, thaw, and re-\nsolve itself into a dew!"
        a = {"scene": "", "speakers": ["HAMLET"], "speaker_aliases": [], "notes": [], "items": [
            {"kind": "line", "speaker": "HAMLET", "text": "O, that this too too solid flesh would melt,"},
            {"kind": "line", "speaker": "HAMLET", "text": "thaw, and resolve itself into a dew!"}]}
        rep, _, _ = imp.validate(raw, a, "Hamlet")
        self.assertTrue(rep.ok, rep.errors)

    def test_coffee_shop_screenplay_passes(self):
        raw = (SAMPLES / "coffee_shop_screenplay.txt").read_text(encoding="utf-8")
        a = json.loads((FIX / "coffee_good.json").read_text(encoding="utf-8"))
        rep, text, stats = imp.validate(raw, a, "DEV")
        self.assertTrue(rep.ok, rep.errors)
        self.assertEqual(stats["your_beats"], 5)
        self.assertIn("[not looking up]\nMAYA: It's a bad one.", text)


class ModelMistakes(unittest.TestCase):
    def test_reworded_line_fails(self):
        a = answer()
        a["items"][0]["text"] = "O Romeo, Romeo! Why are you Romeo?"
        rep, _, _ = imp.validate(RJ_RAW, a, "Juliet")
        self.assertFalse(rep.ok)
        self.assertIn("changed or invented", rep.errors[0])
        self.assertIn("Why are you", rep.errors[0])

    def test_invented_line_fails(self):
        a = answer()
        a["items"].insert(2, {"kind": "line", "speaker": "JULIET", "text": "My love is deeper than the sea."})
        rep, _, _ = imp.validate(RJ_RAW, a, "Juliet")
        self.assertFalse(rep.ok)

    def test_dropped_lines_are_reported(self):
        a = answer()
        del a["items"][9:11]  # "Nor arm, nor face..." and "Belonging to a man..."
        rep, _, _ = imp.validate(RJ_RAW, a, "Juliet")
        self.assertTrue(rep.ok)
        self.assertTrue(any("left out" in w and "Nor arm" in w for w in rep.warnings), rep.warnings)

    def test_out_of_order_is_reported(self):
        a = answer()
        a["items"][1], a["items"][2] = a["items"][2], a["items"][1]
        rep, _, _ = imp.validate(RJ_RAW, a, "Juliet")
        self.assertTrue(any("out of order" in w for w in rep.warnings), rep.warnings)

    def test_guessed_speaker_is_reported(self):
        a = answer()
        a["items"][5]["speaker"] = "BENVOLIO"
        rep, _, _ = imp.validate(RJ_RAW, a, "Juliet")
        self.assertTrue(any("BENVOLIO" in w and "guessed" in w for w in rep.warnings), rep.warnings)

    def test_bad_shape_fails(self):
        rep, text, _ = imp.validate(RJ_RAW, {"items": "nope"}, "Juliet")
        self.assertFalse(rep.ok)
        self.assertIsNone(text)

    def test_line_without_speaker_fails(self):
        a = answer()
        del a["items"][0]["speaker"]
        rep, _, _ = imp.validate(RJ_RAW, a, "Juliet")
        self.assertFalse(rep.ok)


class UserAndLLLProblems(unittest.TestCase):
    def test_unknown_character_suggests_a_name(self):
        rep, _, _ = imp.validate(RJ_RAW, RJ, "Juliett")
        self.assertFalse(rep.ok)
        self.assertIn("Did you mean JULIET", rep.errors[0])

    def test_beat_lll_would_misread_fails(self):
        raw = "KING. Will you yield?\nQUEEN. Never.\nNO."
        a = {"scene": "", "speakers": ["KING", "QUEEN"], "speaker_aliases": [], "notes": [], "items": [
            {"kind": "line", "speaker": "KING", "text": "Will you yield?"},
            {"kind": "line", "speaker": "QUEEN", "text": "Never."},
            {"kind": "line", "speaker": "QUEEN", "text": "NO."}]}  # a bare "NO." line looks like a speaker to LLL
        rep, _, _ = imp.validate(raw, a, "Queen")
        self.assertFalse(rep.ok)
        self.assertTrue(any("LLL would" in e and "NO." in e for e in rep.errors), rep.errors)

    def test_speaker_name_lll_cannot_use_fails(self):
        raw = "1ST WITCH. When shall we three meet again"
        a = {"scene": "", "speakers": ["1ST WITCH"], "speaker_aliases": [], "notes": [], "items": [
            {"kind": "line", "speaker": "1ST WITCH", "text": "When shall we three meet again"}]}
        rep, _, _ = imp.validate(raw, a, None)
        self.assertFalse(rep.ok)


class CommandLine(unittest.TestCase):
    def run_cli(self, fixture, *args):
        out = tempfile.mkdtemp()
        env = dict(os.environ, LLL_CLAUDE_BIN=str(HERE / "fake_claude.py"), FAKE_CLAUDE_ANSWER=str(fixture))
        p = subprocess.run([sys.executable, str(HERE.parent / "import_script.py"),
                            str(SAMPLES / "romeo_and_juliet_messy.txt"), "-t", "Balcony", "-o", out, *args],
                           env=env, capture_output=True, text=True, encoding="utf-8")
        return p, Path(out)

    def test_good_run_writes_piece(self):
        p, out = self.run_cli(FIX / "romeo_good.json", "-c", "Juliet")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for name in ("balcony.txt", "balcony.piece.json", "balcony.model.json", "balcony.report.md"):
            self.assertTrue((out / name).exists(), name)
        piece = json.loads((out / "balcony.piece.json").read_text(encoding="utf-8"))
        self.assertEqual(piece["character"], "Juliet")

    def test_failed_checks_write_no_piece(self):
        bad = Path(tempfile.mkdtemp()) / "bad.json"
        a = answer()
        a["items"][0]["text"] = "Romeo, where are you?"
        bad.write_text(json.dumps(a), encoding="utf-8")
        p, out = self.run_cli(bad, "-c", "Juliet")
        self.assertEqual(p.returncode, 1)
        self.assertFalse((out / "balcony.txt").exists())
        self.assertTrue((out / "balcony.model.json").exists())  # kept for debugging

    def test_replay_skips_the_model(self):
        p, out = self.run_cli(FIX / "romeo_good.json", "-c", "Juliet")
        env = dict(os.environ, LLL_CLAUDE_BIN="/nonexistent/claude")
        p2 = subprocess.run([sys.executable, str(HERE.parent / "import_script.py"),
                             str(SAMPLES / "romeo_and_juliet_messy.txt"), "-t", "Balcony", "-c", "Juliet",
                             "-o", str(out), "--replay", str(out / "balcony.model.json")],
                            env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)

    def test_missing_cli_is_a_clear_error(self):
        env = dict(os.environ, LLL_CLAUDE_BIN="/nonexistent/claude")
        p = subprocess.run([sys.executable, str(HERE.parent / "import_script.py"),
                            str(SAMPLES / "romeo_and_juliet_messy.txt"), "-o", tempfile.mkdtemp()],
                           env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 2)
        self.assertIn("Claude Code CLI", p.stderr)


if __name__ == "__main__":
    unittest.main()
