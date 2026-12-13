#!/usr/bin/env python3
"""Stand-in for `claude -p` in tests: prints a saved answer in Claude Code's JSON envelope.
The answer file comes from the FAKE_CLAUDE_ANSWER environment variable."""
import json, os, sys
sys.stdin.read()
answer = json.load(open(os.environ["FAKE_CLAUDE_ANSWER"], encoding="utf-8"))
print(json.dumps({"type": "result", "is_error": False, "result": "", "structured_output": answer,
                  "total_cost_usd": 0.0, "session_id": "fake"}))
