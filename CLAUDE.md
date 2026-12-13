# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository. The first half is a log of how the project was planned and how it changed. The second half is the technical reference for the artifact.

# Project log

## What I set out to build

This is a piece for my artifacts portfolio. The rule for the portfolio is that each piece has to be something I'll actually use myself after this week. I'm interested in theatre, especially acting, so I chose a monologue memorization tool for learning audition pieces and scenes. The original plan:
- A website with a Shakespearean-themed UI.
- A text box where I paste my monologue.
- The main feature: the site hides my lines while I practice, and a button reveals them when I need a cue.
- After each session, I can write short notes about what I practiced.

## What I asked for, in order (all on 2026-10-18)

1. **Build the tool.** I described the plan above. The agent built it as a single-page artifact called "The Prompt Book".
2. **Make the title and description editable from a hidden button.** I wanted one button that edits the site title and the description under it, available only to me as the developer. Typing "theatre" should show the button, and typing it again should hide it. The agent added an "Edit heading" button that saved the new heading to the artifact's database.
3. **Make my heading changes permanent for everyone, and let me do that myself.** I set the title to "LLL: Line Language Learner" and the description to "Need some help with line-memorization? Last-minute audition prep? Rehearse your monologues and scenes one line at a time with LLL." I asked for these to be set permanently so all users see them. I also wanted to publish future changes myself without asking the agent each time, and to rename the button to something like "edit features". The agent built the heading into the page source and renamed the button "Edit features". It added a "Publish for everyone" action that saves a new version of the page itself.
4. **Write a CLAUDE.md**, then **turn it into this project log**, keeping the artifact reference.

## Decisions

Mine:
- It's a website, not a document or an app I have to install.
- Shakespearean look and feel.
- Lines stay hidden until I ask for a prompt with a button.
- Each practice session ends with notes I can look back on.
- The site is named **LLL: Line Language Learner**.
- Heading changes must reach every user and be permanent. I publish them myself from the page.

Made by the agent, which I kept:
- Three practice modes: Full text, First letters (each word's first letter plus a bar), and Blank.
- Two ways to get help: **Line!** reveals one word at a time, like a prompter, and **Show line** reveals the whole line. Lines are marked as said clean or needing a prompt.
- Scene support. If I name my character, only that character's lines are hidden. Other characters' lines stay visible as cues, and stage directions in brackets stay visible too.
- A rehearsal log for each piece that records my notes along with stats: lines said clean, calls for line, mode and time taken.
- Pieces and notes are saved to my Claude account, so they work across devices. If that isn't available, they're saved in the browser instead.
- An example piece (Helena from *A Midsummer Night's Dream*) appears until I add my own.

## Abandoned or replaced

- **The name "The Prompt Book"** was replaced by LLL: Line Language Learner.
- **Saving the heading in the database** (step 2) was replaced by building it into the page itself (step 3). Database saving showed the heading to users, but the page source, browser tab and gallery title still said "The Prompt Book". The old `site/heading` database entry still exists but is no longer used.
- **The "Edit heading" button** was renamed "Edit features". Its "Save heading" became "Publish for everyone", and "Restore default" became "Revert to published".
- **`prompt-book.html`**, the original working file, was replaced by `index.html`, a full copy of the live page.
# Artifact 3 log: the script importer

## What I set out to build (2026-12-13)

Artifact 3 has to put a model inside something I've built, so it does real work every time it runs. I extended LLL. The slowest part of using LLL is getting a script into it: text copied from a PDF comes with page numbers, headers, abbreviated names like `Jul.` and lines broken in odd places, and I have to clean all of it up by hand. The plan:

- A command-line tool, `importer/import_script.py`, that takes messy script text and writes a piece in LLL's format.
- The model's job is small and clear: read the text and decide its structure (who speaks each beat, what's a stage direction, what's page junk). It runs through Claude Code headless (`claude -p`), so it uses the course's Claude Code access and not the paid API.
- Plain code checks everything the model returns, especially that it **never changes my lines**. For memorizing, a "fixed" or modernized word is worse than no import at all.

## Decisions

Mine:
- Extend LLL instead of starting a new project.
- A script importer, rather than a scene partner or a beat-breakdown tool.
- No paid API key, so it uses `claude -p` and not a model call from inside the web page.

Made by the agent, which I kept:
- **The model returns JSON** in a fixed schema (`--json-schema`) and runs with no tools (`--tools ""`), so all it can do is read and answer.
- **Fidelity is checked word by word against the source.** Typography that looks the same (curly or straight quotes, dashes, words hyphenated across a line break) counts as equal, and so do brackets around directions, but any changed word is an error and no piece is written.
- **Dropped text is a warning, not an error,** because most dropped text is a header or footer. The report lists each run of 4 or more dropped words so I can decide.
- **The code renders the LLL text itself,** then reads it back with a Python copy of LLL's `parse()`, so a beat LLL would misread (for example a bare `NO.`, which looks like a speaker name) fails the import.
- **Every model answer is saved** (`*.model.json`). `--replay` re-runs only the checks on a saved answer, which shows whether a problem came from the model or the code.
- **Tests use a fake `claude`** (`tests/fake_claude.py`) with saved answers, so they're free, fast and the same every run. They feed in the mistakes a model can make and check the code catches each one.
- Output goes to a `.txt` I paste into LLL's **+ New piece**. A `.piece.json` is written too, in case I add an import button to LLL later.

## What changed as it was built

1. Wrote `prompt.md` (the model's instructions) and `import_script.py` (the model call and all the checks).
2. Ran both samples through the fake `claude`. A stage direction that comes just before a new speaker (`(not looking up)` before MAYA's line) was attached to the previous speech. **Changed** the output so a direction leading into a speech starts that speech's block.
3. Wrote 19 tests. One failed because the test was wrong, not the code: a bare `NO.` is only misread by LLL when it isn't the first beat of a speech. **Changed** the test, and made the "beat count differs" error name the beat LLL would misread.
4. **Changed** how the CLI is found (`shutil.which`) so `claude.cmd` works on Windows.
5. **Moved to a new repo**, `TCSS-490-LLL-Script-Importer`. The first push put everything inside a `LLL-with-Script-Importer/` folder, so GitHub Pages showed a 404 (it only looks for `index.html` at the top of the repo). **Fixed** by moving the files to the top with `git mv`.
6. **Ran the tests on my Windows laptop: 3 of 19 failed** with `WinError 193`. The checks were fine, but the tests start a fake `claude` written in Python, and Windows can't run a `.py` file directly. **Changed** the importer to start a `.py` stand-in through Python itself. Two more Windows fixes at the same time: the model's instructions are now passed as a file (`--system-prompt-file`), because a multi-line argument breaks when Windows runs `claude.cmd`, and text sent to and from `claude` is now always UTF-8, so curly quotes and other non-English characters survive.
7. The agent's machine had no signed-in Claude Code, so the real model was not run there. **Next:** run it on my own machine on both samples and one script I'm really working on, then record the results below.

## Real runs

- 2026-12-13, Romeo and Juliet sample (Windows): PASSED in 13.3 s. 22 beats (18 Juliet), 98% of source words used. The model rejoined Juliet's first line, which the page had wrapped. The reported cost was $0.0957, covered by my Claude Code subscription. Loaded the .txt into LLL and rehearsed it: it transferred all lines perfectly, including Juliet's lines being hidden the moment it was added and also adding Romeo's lines as cues.

# Importer reference

- `importer/import_script.py`: the CLI (`--character`, `--title`, `--source`, `--out`, `--model`, `--timeout`, `--replay`, `--force`). Python 3.9+, standard library only.
- `importer/prompt.md`: the model's system prompt. Change this to change what the model decides. Change the code to change what is checked.
- `importer/README.md`: what the model does, what the code checks, and how to debug a bad import.
- `importer/samples/`: messy inputs to try. `importer/tests/`: run with `python3 -m unittest discover importer/tests`.
- `importer/out/` holds generated files and is git-ignored.
- LLL's `parse()` in `index.html` is copied as `lll_parse()` in the importer. If LLL's parsing rules change, update both.
