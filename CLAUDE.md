# CLAUDE.md

This directory is the homebase for OffSec **AI-300 Course** studies.

## Purpose

- Maintain scripts and tooling related to the course.
- Keep concept notes for review and reference.

## Layout

- `scripts/<section>/` — Scripts grouped by course section (e.g. `scripts/recon/`, `scripts/jailbreaks/`). Section-specific shared code lives in `scripts/<section>/lib/`.
- Root (this directory) — Concept notes as Markdown files.

## Note Naming Convention

Concept notes must be prefixed with the course section they belong to, using the format:

```
<section>-<short-kebab-case-topic>.md
```

Examples:
- `1.2-prompt-injection.md`
- `2.1-jailbreaks.md`
- `3.4-rag-exfiltration.md`

This keeps notes ordered by section and easy to scan.

## Conventions

- Prefer editing existing notes/scripts over creating new ones when the topic already has a home.
- Scripts should be self-contained and runnable; document usage at the top of the file.
- Notes should focus on concepts, attack patterns, defenses, and lab takeaways — not transcripts.
