# AI-300 Course Repo

Personal homebase for OffSec **AI-300 (Offensive AI)**. Concept notes and
engagement-ready tooling, organized by course section.

This README is the orientation doc for any AI assistant (or future me) picking
up work here. For the strict project rules, see `CLAUDE.md`.

## Layout

```
ai-300-course/
├── <section>-<topic>.md         # concept notes, prefixed by section
├── scripts/
│   ├── <section>/               # one subfolder per course section
│   │   ├── lib/                 # section-local shared library
│   │   └── *.py                 # scripts that import `from lib import ...`
│   └── tag_stego.py             # ungrouped helpers stay at root for now
├── tests/                       # pytest — smoke + lib unit tests
├── requirements.txt
└── pyproject.toml               # pytest config (testpaths, pythonpath=".")
```

Currently populated sections:

- **`scripts/recon/`** — 17 scripts covering Module 2 (Reconnaissance for AI
  Targets). See `2-recon.md` for the tactical field guide; each script is
  referenced inline there.

## Conventions

### Scripts

- Each top-level script: shebang, top-of-file docstring with a `Usage:` block,
  `argparse` with short+long flags, single responsibility.
- Scripts in `scripts/<section>/` import their section's lib via
  `from lib import http as lib_http` (etc.). This works because Python adds
  the running script's directory to `sys.path`. Don't change to absolute
  imports — it breaks direct invocation.
- All HTTP scripts use the shared auth/transport flags from
  `lib/http.py::add_auth_args()`: `--auth-bearer`, `--auth-basic USER:PASS`,
  `-H/--header K:V` (repeatable), `--insecure/-k`, `--timeout`.
- All scripts that emit results use `lib/output.py`: `--json` toggles
  structured output, otherwise a human-readable summary via a `pretty()`
  function. `emit(args, data, pretty)` routes between them.
- Default behavior: human-readable to stdout. JSON is opt-in.

### Notes

- Prefixed by course section: `2-recon.md`, `1.2-hidden-text-techniques.md`,
  `3.4-rag-exfiltration.md`.
- Concept-focused — attack patterns, defenses, lab takeaways. Not transcripts.
- When a section gets scripts, the note should reference them by path
  (`scripts/<section>/foo.py`).

### Tests

- `tests/test_help_smoke.py` — parametrized, auto-discovers every `*.py`
  under `scripts/` (excluding `lib/`), asserts `--help` exits 0. New scripts
  are picked up automatically.
- `tests/test_*.py` for lib modules — real unit tests, no network. Use
  `respx` for HTTP mocking inside lib tests only.
- Run: `python3 -m pytest tests/`.

### Adding a new section

1. `mkdir scripts/<section>/` (e.g. `scripts/jailbreaks/`).
2. Copy or symlink the lib pattern if scripts need HTTP/output helpers.
   Section-local lib avoids cross-section coupling. If two sections grow a
   genuinely shared helper, promote it deliberately.
3. Write the concept note at the repo root: `<section>-<topic>.md`.
4. Tests auto-pick-up new scripts via the `rglob` walk in
   `test_help_smoke.py`.

## Shared library (`scripts/recon/lib/`)

Reference implementation — copy this shape into future sections if HTTP work
is involved:

- `http.py` — `add_auth_args(parser)`, `headers_from_args(args)`,
  `client_from_args(args, async_client=False)`, `retry()` decorator.
- `output.py` — `add_output_args(parser)`, `emit(args, data, pretty_fn)`,
  `section(title)`, `kv(key, value)`.
- `openai_compat.py` — `chat(client, base_url, messages, model=None,
  path="/v1/chat/completions")`, `parse_chat_response(resp)`,
  `detect_inference_family()`. Tolerant of OpenAI / Ollama / TGI shapes.
- `dossier.py` — `Dossier` dataclass + `merge(a, b)` for the cross-phase
  driver. JSON round-trip via `to_json()` / `from_json()`.

## Engagement context

The recon suite is designed to be run against live targets during an OffSec
lab engagement. NovaTech lab targets sit on 192.168.50.0/24 (chat01–04,
kb01–02, git01). Driver flow:

```
recon_session.py http://target/ --out /tmp/target.json   # full sweep → dossier
recon_diff.py    a.json b.json                            # compare two targets
```

A future Claude skill is planned to wrap these scripts as guided recon steps
during an engagement — keep scripts self-contained so the skill can call
them without surgery.

## Setup

```
pip install -r requirements.txt
python3 -m pytest tests/             # should be all green
```
