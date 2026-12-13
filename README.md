# LLL: Line Language Learner, with a script importer

**Live site:** https://pixelgaming457.github.io/TCSS-490-LLL-Script-Importer/

LLL (`index.html`) is a website for memorizing monologues and scenes: it hides your lines and gives you a prompt when you need one. That was Artifact 2.

**Artifact 3** is the script importer in [`importer/`](importer/). It turns messy script text (copied from a PDF, with page numbers, headers, abbreviated names and wrapped lines) into a piece LLL can use. **Claude does part of the work every time it runs:** Claude Code, run headless with `claude -p`, reads the text and decides who speaks each line and what's a stage direction. Plain Python code then checks everything Claude returns, including that every line is word for word from the source. [`importer/README.md`](importer/README.md) explains exactly what the model does and what the code checks. The log of plans and changes is in [`CLAUDE.md`](CLAUDE.md).

## Testing it

You need Python 3.9 or newer. The importer uses the standard library only, so there's nothing to install. Run every command from the top of the repo.

### 1. See a real run without running anything

[`importer/examples/`](importer/examples/) holds the files from a real run on the Romeo and Juliet sample:

- `*.model.json`: Claude's answer, exactly as it came back
- `*.report.md`: what the code's checks found
- `*.txt`: the piece that was pasted into LLL

### 2. Run the checks without Claude (free, about 1 second)

```
python -m unittest discover importer/tests
```

There are 19 tests. They use a fake `claude` that returns saved answers, and feed in the mistakes a model can make (reworded, invented, dropped or reordered lines, guessed speakers, bad JSON) to show the code catches each one.

You can also re-check the saved real answer from Claude without calling Claude again:

```
python importer/import_script.py importer/samples/romeo_and_juliet_messy.txt -c Juliet -t "Wherefore art thou Romeo" --out importer/replay-out --replay importer/examples/wherefore-art-thou-romeo.model.json
```

### 3. A real run with Claude

This needs [Claude Code](https://docs.claude.com/en/docs/claude-code/overview) installed and signed in. Check that `claude -p "say ok"` replies. Then:

```
python importer/import_script.py importer/samples/romeo_and_juliet_messy.txt -c Juliet -t "Wherefore art thou Romeo"
python importer/import_script.py importer/samples/coffee_shop_screenplay.txt -c Dev
```

Each run makes one `claude -p` call, about 15 seconds. It prints a report and writes the piece to `importer/out/`. To try it in LLL, open the live site, click **+ New piece**, enter the character name, and paste in the `.txt` file.

You can also try any script text of your own: save it as a `.txt` file and pass `-c` with the character you'd play.

On macOS or Linux, use `python3` instead of `python`.
