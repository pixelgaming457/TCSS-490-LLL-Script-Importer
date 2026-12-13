# LLL script importer

Typing a scene into LLL one line at a time is slow, and copying text out of a PDF gives you page numbers, headers, line numbers, abbreviated names (`Jul.`, `Rom.`) and lines broken in odd places. The importer turns that messy text into a piece LLL can use right away.

```
python3 importer/import_script.py importer/samples/romeo_and_juliet_messy.txt \
    --character Juliet --title "Wherefore art thou Romeo" --source "Romeo and Juliet, II.ii"
```

It writes four files to `importer/out/`:

| File | What it is |
|---|---|
| `<title>.txt` | The piece in LLL's format. In LLL, click **+ New piece**, fill in the title and your character, and paste this into **Text**. |
| `<title>.piece.json` | The same piece with its title, source and character, ready for an import button later. |
| `<title>.model.json` | Exactly what the model answered, saved so a bad import can be traced back to the model or the code. |
| `<title>.report.md` | The results of the checks, plus any notes from the model. |

Exit codes: `0` passed, `1` the checks failed (no piece written unless `--force`), `2` the model call failed.

## Requirements

- Python 3.9 or newer, standard library only.
- Claude Code installed and signed in. The importer runs `claude -p` once per import, so it uses the course's Claude Code access and not the paid API.

## Who does what

The model's part is kept small on purpose, so when something goes wrong it's clear whether the model or the code caused it.

### The model (`claude -p`, instructions in [`prompt.md`](prompt.md))

The model reads the raw text once and decides its **structure**:

- who speaks each beat, giving every speaker one consistent full name (`Jul.` becomes `JULIET`)
- which text is a stage direction
- which text is page junk to drop (headers, footers, page and line numbers)
- where to rejoin lines the page broke, and where to split long prose into beats
- the scene heading
- notes about anything it had to guess

It returns JSON in a fixed schema (`SCHEMA` in `import_script.py`, enforced with `--json-schema`). It runs with no tools (`--tools ""`), so it can only read and answer.

### The code (`import_script.py`)

The code does everything else and **doesn't take the model's word for anything**:

1. **Calls the model** and saves its answer.
2. **Re-checks the JSON shape.** Every line has a speaker and text, the kinds are known, and there is at least one line.
3. **Fidelity (an error if it fails).** Every beat and direction has to be the source's own words. Curly and straight quotes, dashes, spacing, and words hyphenated across a line break count as the same, but any changed, modernized or invented word fails the import and the report says where it stopped matching. Line numbers inside a beat are skipped automatically. Skipping other words is allowed for up to 6 words and gives a warning.
4. **Order (a warning).** Beats should appear in the same order as the source.
5. **Coverage (a warning).** Any run of 4 or more source words that no beat used is listed, so you can tell a dropped line from a dropped footer. The report shows the share of source words used.
6. **Speakers.** Names are upper-cased to LLL's rules. It's an error if LLL can't use a name (for example `1ST WITCH`) or if your `--character` has no lines, and the report suggests the closest name. A name that never appears in the source, even as one of its abbreviations, gets a warning that the model may have guessed it.
7. **Rendering** into LLL's text format: `NAME: beat`, one beat per line, `[directions]`, and a blank line between speeches.
8. **LLL round trip (an error if it fails).** A Python port of LLL's own `parse()` reads the rendered text back. If LLL would see any beat differently (for example a bare `NO.` that LLL would take for a speaker name), the import fails.

### Debugging a bad import

- If the report has a **fidelity error**, the model changed the text. Look at `<title>.model.json`.
- If the **speakers are wrong but the text is right**, the model misread the structure. Add a note to `prompt.md` or pass `--character`.
- If the model's JSON looks right but the piece is wrong, the bug is in the code. Re-run without calling the model:

  ```
  python3 importer/import_script.py raw.txt -c Juliet --replay importer/out/<title>.model.json
  ```

## Tests

```
python3 -m unittest discover importer/tests
```

The tests never call the model. `tests/fake_claude.py` stands in for `claude` (picked with the `LLL_CLAUDE_BIN` environment variable) and returns saved answers from `tests/fixtures/`. The tests feed in the mistakes a model can make (reworded lines, invented lines, dropped lines, reordered lines, guessed speakers, bad JSON) plus LLL quirks, and check that the code catches each one.

`samples/` has two messy inputs to try:

- `romeo_and_juliet_messy.txt`: a PDF-style copy of the balcony scene with a page header, line numbers, abbreviated names and a wrapped line.
- `coffee_shop_screenplay.txt`: a short original screenplay-format scene with names on their own lines and a parenthetical.
