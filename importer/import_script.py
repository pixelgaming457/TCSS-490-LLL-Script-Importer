#!/usr/bin/env python3
"""LLL script importer.

Turns messy script text (copied from a PDF, a website, OCR, ...) into a piece
that LLL (Line Language Learner) can rehearse.

    python3 importer/import_script.py raw.txt --character JULIET --title "Wherefore art thou"

The work is split in two, on purpose:

* The MODEL (Claude Code, run headless with `claude -p`) reads the raw text and
  decides the structure: who speaks each beat, what is a stage direction, what is
  page junk. It returns JSON that must match SCHEMA below.
* This CODE does everything else: it calls the model, re-checks the JSON, checks
  every beat against the source so nothing is invented, reworded or reordered,
  reports source text that went missing, checks speaker names, renders the piece
  in LLL's text format and parses it back the way LLL does, and writes the files.

See importer/README.md for the full list of what each side is responsible for.
Standard library only.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROMPT_FILE = HERE / "prompt.md"
DEFAULT_OUT = HERE / "out"

# What the model must return. Passed to `claude -p --json-schema` and re-checked below.
SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["scene", "speakers", "speaker_aliases", "items", "notes"],
    "properties": {
        "scene": {"type": "string"},
        "speakers": {"type": "array", "items": {"type": "string"}},
        "speaker_aliases": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "aliases"],
                "properties": {
                    "name": {"type": "string"},
                    "aliases": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["kind"],
                "properties": {
                    "kind": {"enum": ["line", "direction", "break"]},
                    "speaker": {"type": "string"},
                    "text": {"type": "string"},
                },
            },
        },
        "notes": {"type": "array", "items": {"type": "string"}},
    },
}

# How far a beat may stray from one contiguous run of source words: tokens made only of
# digits (line and page numbers) are always skippable; up to this many other tokens
# (a page header in the middle of a wrapped line) may be skipped, with a warning.
MAX_SKIP = 6
# A run of at least this many source words that no beat used is reported as possibly dropped.
DROP_RUN = 4


class ImportFailed(Exception):
    """Calling the model failed (not a validation problem)."""


# ---------------------------------------------------------------- the model's part

def call_model(raw: str, character: str | None, model: str | None, timeout: int) -> tuple[dict, dict]:
    """Run `claude -p` once. Returns (structured result, metadata)."""
    claude = os.environ.get("LLL_CLAUDE_BIN", "claude")
    if claude.endswith(".py"):
        launcher = [sys.executable, claude]  # a Python stand-in (the tests); Windows can't run .py files directly
    else:
        launcher = [shutil.which(claude) or claude]  # finds claude.exe / claude.cmd on Windows
    hint = f"The actor plays {character}.\n" if character else ""
    message = f"{hint}Here is the raw script text, between the markers.\n<<<SCRIPT\n{raw}\nSCRIPT>>>\n"
    cmd = launcher + [
        "-p",
        "--output-format", "json",
        "--json-schema", json.dumps(SCHEMA, separators=(",", ":")),
        # The prompt is passed as a file, not as text: multi-line arguments break on Windows.
        "--system-prompt-file", str(PROMPT_FILE),
        "--tools", "",                 # the model only reads and answers; no tools
        "--no-session-persistence",
    ]
    if model:
        cmd += ["--model", model]
    started = time.time()
    try:
        proc = subprocess.run(cmd, input=message, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except (FileNotFoundError, OSError) as e:
        if not isinstance(e, FileNotFoundError):
            raise ImportFailed(f"Could not start '{launcher[-1]}': {e}")
        raise ImportFailed(f"Could not find the Claude Code CLI ('{claude}'). Is Claude Code installed and on your PATH?")
    except subprocess.TimeoutExpired:
        raise ImportFailed(f"The model took longer than {timeout} s. Try a shorter excerpt or a larger --timeout.")
    seconds = time.time() - started
    if proc.returncode != 0:
        raise ImportFailed(f"claude -p exited with code {proc.returncode}:\n{(proc.stderr or proc.stdout).strip()[:2000]}")
    try:
        envelope = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise ImportFailed("claude -p did not return JSON:\n" + proc.stdout[:2000])
    if envelope.get("is_error"):
        raise ImportFailed("The model reported an error: " + str(envelope.get("result"))[:2000])
    result = envelope.get("structured_output")
    if result is None:  # fall back to the text answer, minus any code fence
        text = str(envelope.get("result", "")).strip()
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
        try:
            result = json.loads(text)
        except json.JSONDecodeError:
            raise ImportFailed("The model's answer was not JSON:\n" + text[:2000])
    meta = {
        "seconds": round(seconds, 1),
        "cost_usd": envelope.get("total_cost_usd"),
        "model": model or "default",
        "session_id": envelope.get("session_id"),
    }
    return result, meta


# ---------------------------------------------------------------- the code's part

@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    info: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def check_shape(result, rep: Report) -> dict | None:
    """Re-check the model's JSON against SCHEMA (the CLI should have, but we don't trust it blindly)."""
    if not isinstance(result, dict):
        rep.errors.append("The model's answer is not a JSON object.")
        return None
    for key, kind in (("scene", str), ("speakers", list), ("speaker_aliases", list), ("items", list), ("notes", list)):
        if not isinstance(result.get(key), kind):
            rep.errors.append(f"The model's answer is missing '{key}' or it has the wrong type.")
    if rep.errors:
        return None
    for i, it in enumerate(result["items"], 1):
        if not isinstance(it, dict) or it.get("kind") not in ("line", "direction", "break"):
            rep.errors.append(f"Item {i} has an unknown kind: {it!r}")
            continue
        if it["kind"] in ("line", "direction") and not str(it.get("text", "")).strip():
            rep.errors.append(f"Item {i} ({it['kind']}) has no text.")
        if it["kind"] == "line" and not str(it.get("speaker", "")).strip():
            rep.errors.append(f"Item {i} is a line with no speaker: {it.get('text')!r}")
    if not any(it.get("kind") == "line" for it in result["items"] if isinstance(it, dict)):
        rep.errors.append("The model found no dialogue at all.")
    return None if rep.errors else result


_CHAR_MAP = str.maketrans({
    "‘": "'", "’": "'", "‛": "'", "′": "'",
    "“": '"', "”": '"', "‟": '"', "″": '"',
    "–": "-", "—": "-", "―": "-", "−": "-",
    " ": " ", " ": " ", " ": " ", "­": None,
})


def normalize(text: str) -> str:
    """Make typography that the eye can't tell apart compare equal (curly vs straight quotes, dashes, odd spaces)."""
    text = text.translate(_CHAR_MAP).replace("…", "...")
    return re.sub(r"(\w)-[ \t]*\r?\n[ \t]*(?=[a-z])", r"\1", text)  # re-join words hyphenated across a line break


def tokens(text: str) -> list[str]:
    return normalize(text).split()


def key(tok: str) -> str:
    """Comparison key for one word: brackets around directions and hyphens don't count."""
    k = tok.strip("[]()").replace("-", "")
    return k or tok


def is_number(tok: str) -> bool:
    return bool(re.fullmatch(r"[\[(]?\d+[\])]?[.:]?", tok))


def match_beat(src_keys: list[str], src_toks: list[str], beat: list[str], start: int):
    """Find `beat` as a near-contiguous run in the source at or after `start`.
    Returns (first, last, matched indices, skipped non-number tokens) or None."""
    bk = [key(t) for t in beat]
    n = len(src_keys)
    for s in range(start, n):
        if src_keys[s] != bk[0]:
            continue
        idx, skipped, j, i = [s], [], 1, s + 1
        while j < len(bk) and i < n:
            if src_keys[i] == bk[j]:
                idx.append(i); j += 1
            elif is_number(src_toks[i]):
                pass
            elif len(skipped) < MAX_SKIP:
                skipped.append(i)
            else:
                break
            i += 1
        if j == len(bk):
            return s, idx[-1], idx, [k for k in skipped if k < idx[-1]]
    return None


def longest_prefix(src_keys: list[str], beat: list[str]) -> int:
    """How many leading words of the beat appear in a row somewhere in the source (for error messages)."""
    bk = [key(t) for t in beat]
    best = 0
    for s in range(len(src_keys)):
        k = 0
        while k < len(bk) and s + k < len(src_keys) and src_keys[s + k] == bk[k]:
            k += 1
        best = max(best, k)
    return best


def check_fidelity(raw: str, result: dict, rep: Report) -> float:
    """Every beat and direction must be the source's own words, in the source's order.
    Returns the share of source words that ended up in the piece."""
    src_toks = tokens(raw)
    src_keys = [key(t) for t in src_toks]
    covered = [False] * len(src_toks)
    cursor = 0
    for i, it in enumerate(result["items"], 1):
        if it["kind"] == "break":
            continue
        beat = tokens(it["text"])
        label = f"Item {i} ({it['kind']}{', ' + it['speaker'] if it['kind'] == 'line' else ''})"
        hit = match_beat(src_keys, src_toks, beat, cursor)
        if hit is None:
            hit = match_beat(src_keys, src_toks, beat, 0)
            if hit:
                rep.warnings.append(f"{label} is out of order compared with the source: {it['text']!r}")
        if hit is None:
            k = longest_prefix(src_keys, beat)
            where = f" The text stops matching at {' '.join(beat[k:k + 4])!r}." if k else ""
            rep.errors.append(f"{label} is not in the source as written (changed or invented text): {it['text']!r}.{where}")
            continue
        first, last, idx, skipped = hit
        for k in idx:
            covered[k] = True
        if skipped:
            rep.warnings.append(f"{label} jumps over source text {' '.join(src_toks[k] for k in skipped)!r}. "
                                f"Check that this is page junk and not a missing word.")
        cursor = max(cursor, last + 1)

    # Source words no beat used, ignoring numbers, speaker labels and the scene heading.
    ignore = set()
    for sp in result["speakers"]:
        ignore.update(key(t).upper().strip(".:,") for t in tokens(sp))
    for a in result["speaker_aliases"]:
        for name in [a.get("name", "")] + list(a.get("aliases", [])):
            ignore.update(key(t).upper().strip(".:,") for t in tokens(name))
    ignore.update(key(t).upper().strip(".:,") for t in tokens(result.get("scene", "")))
    ignore.discard("")
    countable = [not covered[i] and not is_number(t) and key(t).upper().strip(".:,") not in ignore
                 for i, t in enumerate(src_toks)]
    total = sum(1 for i, t in enumerate(src_toks) if covered[i] or countable[i])
    run: list[int] = []
    for i in range(len(src_toks) + 1):
        if i < len(src_toks) and countable[i]:
            run.append(i)
            continue
        if i < len(src_toks) and not covered[i]:
            continue  # an ignorable word doesn't break a run of missing words
        if len(run) >= DROP_RUN:
            rep.warnings.append(f"{len(run)} words of the source were left out: "
                                f"{' '.join(src_toks[k] for k in run)!r}. Fine if this is a header or footer.")
        run = []
    return sum(covered) / total if total else 1.0


LLL_NAME = re.compile(r"[A-Z][A-Z0-9 .'\-]{0,29}[A-Z0-9.']?")


def lll_name(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().upper().rstrip(".:"))


def check_speakers(raw: str, result: dict, character: str | None, rep: Report) -> list[str]:
    """Speaker names must be usable by LLL and appear in the source; the actor's character must be one of them."""
    source = normalize(raw).upper()
    aliases = {lll_name(a["name"]): [x for x in a.get("aliases", []) if x.strip()] for a in result["speaker_aliases"]}
    used = []
    for it in result["items"]:
        if it["kind"] == "line":
            n = lll_name(it["speaker"])
            if n not in used:
                used.append(n)
    for n in used:
        if not (LLL_NAME.fullmatch(n) and re.search(r"[A-Z]{2}", n)):
            rep.errors.append(f"Speaker {n!r} can't be used in LLL: a name must start with a letter, have two capital "
                              f"letters in a row, and use only letters, digits, spaces and . ' - (up to 31 characters).")
        forms = [n] + aliases.get(n, [])
        if not any(normalize(f).upper().strip() in source for f in forms):
            rep.warnings.append(f"Speaker {n!r} (or the forms {aliases.get(n, [])}) doesn't appear in the source. "
                                f"The model may have guessed this name.")
    if character:
        me = lll_name(character)
        if me not in used:
            close = difflib.get_close_matches(me, used, n=3, cutoff=0.5)
            hint = f" Did you mean {', '.join(close)}?" if close else f" Speakers found: {', '.join(used)}."
            rep.errors.append(f"Your character {me!r} has no lines in this import.{hint}")
    else:
        rep.info.append(f"No --character given, so LLL will treat every line as yours. Speakers found: {', '.join(used)}.")
    return used


def render(result: dict) -> str:
    """Write the piece in LLL's text format: 'NAME: first beat', one beat per line, [directions], blank line between speeches."""
    out: list[str] = []
    prev = None
    lead_in = False  # True while directions are leading into the next speaker's speech
    items = result["items"]
    for n, it in enumerate(items):
        if it["kind"] == "break":
            if out and out[-1] != "":
                out.append("")
            prev = None
            continue
        text = " ".join(tokens(it["text"]))
        if it["kind"] == "direction":
            # A direction that leads into a new speaker's speech goes with that speech, not the one before.
            nxt = next((x for x in items[n + 1:] if x["kind"] != "direction"), None)
            if nxt and nxt["kind"] == "line" and lll_name(nxt["speaker"]) != prev and not lead_in:
                if out and out[-1] != "":
                    out.append("")
                lead_in = True
            out.append(f"[{text.strip('[]() ')}]")
            continue
        sp = lll_name(it["speaker"])
        if sp != prev:
            if out and out[-1] != "" and not lead_in:
                out.append("")
            out.append(f"{sp}: {text}")
            prev = sp
        else:
            out.append(text)
        lead_in = False
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n"


def lll_parse(text: str) -> list[dict]:
    """A port of parse() from LLL's index.html (rows only), so we can see the piece the way LLL will."""
    rows: list[dict] = []
    speaker = None
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            continue
        if re.fullmatch(r"[\[(].*[\])]", line):
            rows.append({"kind": "dir", "text": line}); continue
        alone = re.fullmatch(r"([A-Z][A-Z0-9 .'\-]*[A-Z0-9])\.?", line)
        if alone and 2 <= len(alone.group(1)) <= 30 and re.search(r"[A-Z]{2}", alone.group(1)):
            speaker = re.sub(r"\s+", " ", alone.group(1))
            rows.append({"kind": "speaker", "name": speaker}); continue
        m = re.fullmatch(r"([A-Z][A-Za-z0-9 .'\-]{0,30}?)\s*:\s*(.*)", line)
        body = line
        if m and m.group(1) == m.group(1).upper() and re.search(r"[A-Z]{2}", m.group(1)):
            speaker = re.sub(r"\s+", " ", m.group(1).strip())
            rows.append({"kind": "speaker", "name": speaker})
            body = m.group(2)
            if not body:
                continue
        rows.append({"kind": "line", "text": body, "speaker": speaker})
    return rows


def check_lll(text: str, result: dict, rep: Report) -> None:
    """Parse the rendered text with LLL's rules and make sure every beat comes back as intended."""
    want = [("line", lll_name(it["speaker"]), " ".join(tokens(it["text"]))) if it["kind"] == "line"
            else ("dir", None, None) for it in result["items"] if it["kind"] != "break"]
    got = [("line", r["speaker"], r["text"]) if r["kind"] == "line" else ("dir", None, None)
           for r in lll_parse(text) if r["kind"] != "speaker"]
    if want == got:
        return
    for k, (w, g) in enumerate(zip(want, got)):
        if w != g:
            rep.errors.append(f"LLL would read beat {k + 1} differently from what was intended "
                              f"(intended {w[0]} {w[2] or ''!r} by {w[1]}, LLL sees {g[0]} {g[2] or ''!r} by {g[1]}). "
                              f"A beat that is all capitals, or wrapped in brackets, looks like a speaker or a direction to LLL.")
            return
    lost = want[min(len(want), len(got))] if len(want) > len(got) else None
    which = f" LLL would read beat {len(got) + 1} ({lost[2]!r}) as something else" if lost and lost[2] else ""
    rep.errors.append(f"LLL would find {len(got)} beats, but the import has {len(want)}.{which}. "
                      f"A beat that is all capitals, or wrapped in brackets, looks like a speaker or a direction to LLL.")


def validate(raw: str, result, character: str | None) -> tuple[Report, str | None, dict]:
    """Run every check. Returns (report, LLL text or None, stats)."""
    rep = Report()
    stats: dict = {}
    data = check_shape(result, rep)
    if data is None:
        return rep, None, stats
    stats["coverage"] = check_fidelity(raw, data, rep)
    speakers = check_speakers(raw, data, character, rep)
    text = render(data)
    check_lll(text, data, rep)
    me = lll_name(character) if character else None
    stats.update(
        speakers=speakers,
        beats=sum(1 for it in data["items"] if it["kind"] == "line"),
        your_beats=sum(1 for it in data["items"] if it["kind"] == "line" and (me is None or lll_name(it["speaker"]) == me)),
        directions=sum(1 for it in data["items"] if it["kind"] == "direction"),
    )
    if stats["coverage"] < 0.85:
        rep.warnings.append(f"Only {stats['coverage']:.0%} of the source's words made it into the piece.")
    return rep, text, stats


# ---------------------------------------------------------------- command line

def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "piece"


def report_markdown(args, stats, rep: Report, meta: dict, notes: list[str], scene: str) -> str:
    lines = [f"# Import report: {args.title}", ""]
    lines.append(f"- Source file: `{args.script}`")
    if scene:
        lines.append(f"- Scene (from the model): {scene}")
    if meta:
        cost = f", reported cost ${meta['cost_usd']:.4f}" if isinstance(meta.get("cost_usd"), (int, float)) else ""
        lines.append(f"- Model call: {meta.get('model')}, {meta.get('seconds')} s{cost}")
    if stats:
        lines.append(f"- Speakers: {', '.join(stats.get('speakers', []))}")
        lines.append(f"- Beats: {stats.get('beats')} ({stats.get('your_beats')} yours), directions: {stats.get('directions')}")
        lines.append(f"- Source words used: {stats.get('coverage', 0):.0%}")
    lines.append(f"- Result: {'PASSED' if rep.ok else 'FAILED'}")
    for title, items in (("Errors (code)", rep.errors), ("Warnings (code)", rep.warnings),
                         ("Info", rep.info), ("Notes from the model", notes)):
        if items:
            lines += ["", f"## {title}", ""] + [f"- {x}" for x in items]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Turn messy script text into an LLL piece, with Claude reading the structure and code checking it.")
    ap.add_argument("script", help="raw script text file ('-' for stdin)")
    ap.add_argument("--character", "-c", help="the character you play, e.g. JULIET")
    ap.add_argument("--title", "-t", help="title for the piece (default: the file name)")
    ap.add_argument("--source", "-s", default="", help="play and scene, e.g. 'Romeo and Juliet, II.ii'")
    ap.add_argument("--out", "-o", default=str(DEFAULT_OUT), help="folder for the output files")
    ap.add_argument("--model", help="Claude model alias to pass to claude -p (default: Claude Code's default)")
    ap.add_argument("--timeout", type=int, default=300, help="seconds to wait for the model")
    ap.add_argument("--replay", metavar="MODEL_JSON", help="skip the model and re-check a saved *.model.json answer")
    ap.add_argument("--force", action="store_true", help="write the piece even if checks fail")
    args = ap.parse_args(argv)

    raw = sys.stdin.read() if args.script == "-" else Path(args.script).read_text(encoding="utf-8")
    if not raw.strip():
        print("The script file is empty.", file=sys.stderr)
        return 2
    args.title = args.title or (Path(args.script).stem.replace("_", " ").replace("-", " ") if args.script != "-" else "Imported piece")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    slug = slugify(args.title)

    meta: dict = {}
    if args.replay:
        saved = json.loads(Path(args.replay).read_text(encoding="utf-8"))
        result, meta = saved.get("result", saved), saved.get("meta", {})
        print(f"Re-checking the saved model answer in {args.replay} (no model call).")
    else:
        print("Asking Claude to read the script structure...", flush=True)
        try:
            result, meta = call_model(raw, args.character, args.model, args.timeout)
        except ImportFailed as e:
            print(f"Model step failed: {e}", file=sys.stderr)
            return 2
        (out / f"{slug}.model.json").write_text(json.dumps({"meta": meta, "result": result}, indent=2, ensure_ascii=False), encoding="utf-8")

    rep, text, stats = validate(raw, result, args.character)
    notes = result.get("notes", []) if isinstance(result, dict) else []
    scene = result.get("scene", "") if isinstance(result, dict) else ""
    report = report_markdown(args, stats, rep, meta, notes, scene)
    (out / f"{slug}.report.md").write_text(report, encoding="utf-8")
    print(report)

    if text is None or (not rep.ok and not args.force):
        print(f"No piece written. Fix the problems above, or use --force. The model's answer is in {out / (slug + '.model.json')}.")
        return 1
    source = args.source or scene
    (out / f"{slug}.txt").write_text(text, encoding="utf-8")
    piece = {"title": args.title, "source": source, "character": (args.character or "").strip(), "text": text.rstrip("\n")}
    (out / f"{slug}.piece.json").write_text(json.dumps(piece, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {out / (slug + '.txt')}")
    print("In LLL: + New piece, fill in the title" + (f", 'Play & scene' ({source})" if source else "")
          + (f" and 'Your character' ({args.character})" if args.character else "")
          + ", then paste the .txt into Text.")
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
