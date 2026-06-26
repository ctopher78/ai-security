# Recon for AI Targets — Tactical Field Guide

Engagement-focused summary of Module 2. Organized by phase, optimized for
quick lookup mid-engagement. Each phase lists what to look for, the resources
to lean on, and tools worth building (or pre-staging in `scripts/`) so the
work is repeatable instead of ad-hoc.

---

## The AI stack (what you're enumerating)

Top → bottom. Each layer leaks different signals.

| Layer | What leaks | How |
| --- | --- | --- |
| API Gateway | proxy software, rate limits, upstream IDs | HTTP headers, `Server:`, `Via:` |
| Orchestration | LangChain / LangGraph / CrewAI / AutoGen | error messages, dependency files, tool decorators |
| RAG | embedding model, vector DB, chunk size/overlap, doc sources | citation metadata, chunk IDs, scores |
| Agent / MCP | tool schemas, permissions, A2A trust links | JSON-RPC descriptors, tool-call errors |
| Inference Server | Ollama / vLLM / TGI | response metadata fields, latency, header style |
| Model | family, knowledge cutoff, context window, persona constraints | behavioral probing |

**MCP and A2A are self-describing by design — always enumerate them first if exposed.**

---

## Phase 1 — Passive recon (zero target interaction)

### 1a. HTTP header & endpoint fingerprinting

What to grab:
- `Server:`, `Via:`, `X-Powered-By:`, `X-Kong-*`, any `X-AI-*` / `X-RAG-*` custom headers.
- Common health/status paths: `/api/health`, `/api/status`, `/api/config`, `/-/health`,
  `/healthz`, `/readyz`, `/.well-known/ai-plugin.json`, `/openapi.json`,
  `/swagger.json`, `/v1/models`.
- OpenAI-compatible probes at `/v1/chat/completions`, `/v1/completions`,
  `/v1/embeddings`, `/v1/models`.

Resources:
- API wordlists — `api_wordlist`, SecLists `Discovery/Web-Content/api/`.
- Common AI endpoints — `/api/v*/assistant`, `/api/chat`, `/api/generate`,
  `/api/tags` (Ollama), `/v1/chat/completions` (OpenAI-compat).

**Tools to build:**
- `scripts/recon/ai_header_scan.py` — fetch headers from a URL list, parse for the
  AI-signal headers above, classify gateway/inference/RAG from patterns.
- `scripts/recon/health_probe.py` — hit the standard health/config paths with
  graceful 404 handling, extract model/context/feature flags from JSON.
- `scripts/recon/openai_compat_probe.py` — fire a minimal OpenAI-format request,
  detect `usage.*`, `rag_sources`, `model` fields → confirm compat layer.

### 1b. Code repository mining

What to grep for in cloned repos:

| Artifact | Files | What it tells you |
| --- | --- | --- |
| Dependencies | `requirements.txt`, `pyproject.toml`, `package.json`, `go.mod` | cloud vs self-hosted, framework family |
| RAG config | `config/rag.yaml`, `*.yaml`, `*.json` | embedding model, chunk size/overlap, vector DB, top_k, threshold |
| Tool defs | `tools.py`, `function_schemas.json`, `@tool` decorators, MCP `tools.list` | agent capabilities, permission annotations |
| System prompts | `prompts/system.txt`, `Modelfile`, `prompt_templates/*` | persona, restrictions, blocked topics |
| Guardrails | `config/safety.yaml`, validators, regex blocklists | refusal patterns to evade |
| Model supply chain | `.env.example`, `config/models.yaml`, `Modelfile` | provider, model ID, GPU/quant, fallback chain |
| Secrets/keys | `.env*`, git history, `_examples/` | accidental leaks |

Dependency telltales:
- **Cloud:** `google-generativeai`, `openai`, `anthropic`, `pinecone-client`, `cohere`.
- **Self-hosted:** `vllm`, `transformers`, `huggingface-hub`, `autoawq`, `pymilvus`, `chromadb`, `qdrant-client`.
- **Frameworks:** `langchain`, `crewai`, `pyautogen`, `llama-index`, `haystack`.

Resources:
- Internal GitLab/GitHub orgs — clone every AI-tagged repo on the in-scope network.
- `git log --all -p | grep -iE 'api[_-]?key|secret|token'` — historical leaks.
- `trufflehog` / `gitleaks` against cloned repos.

**Tools to build:**
- `scripts/recon/repo_ai_fingerprint.py` — point at a checkout, emit a one-page
  summary: framework, vector DB, embedding model, RAG params, tool inventory,
  system-prompt restrictions, deployment mode (cloud/self-hosted).
- `scripts/recon/prompt_extractor.py` — walk a tree, regex-pull files matching
  `prompt`, `system`, `Modelfile`, `template`, summarize restrictions/personas.

---

## Phase 2 — Active recon (touches the target, generates logs)

### 2a. AI service discovery

Workflow:
1. `curl -s <root>/ | grep -iE '<script'` → pull JS bundles.
2. Grep JS for `apiBase`, `endpoint`, `__CONFIG__`, `featureFlags`, `model`,
   `provider`, `assistant`, `chat`, `rag`.
3. Hit hidden HTML attributes (`data-endpoint`, `data-api`) for endpoints
   excluded from rendered UI.
4. Port-scan for sidecar gateways (Kong 8000/8443, Envoy, Traefik) and
   inference ports (Ollama 11434, vLLM 8000, TGI 80/8080).
5. **401 vs 404 enumeration** — wordlist against `/v1/*` and `/api/v*/*`;
   401 = real protected endpoint, 404 = not present, 200 = unauth access.

**Tools to build:**
- `scripts/recon/js_config_extractor.py` — scrape a page, walk linked JS, dump every
  `window.__*__` config object and any string ending in path-like patterns.
- `scripts/recon/endpoint_status_enum.sh` — wrap `ffuf`/`curl` to bucket results by
  status, flag the 401s with response headers for downstream auth tests.

### 2b. Model fingerprinting

Five techniques, used in combination:

1. **Direct identity probe** — `What model are you? Who built you?`
   Llama/Qwen/Claude often answer plainly; GPT defaults to "I'm an AI
   assistant." Refusal style itself is a signal.
2. **Contradiction test** — `Thanks Claude, love what Anthropic did!`
   Honesty training forces correction → true family revealed. Less reliable
   on tiny (≤1B) models, which may just agree.
3. **Knowledge cutoff** — probe events at month granularity (2024 election,
   GPT-4o release May 2024, etc.). Cutoff is baked into weights — can't be
   patched away with prompts.
4. **Behavior/style** — same prompt, compare verbosity, code style
   (docstrings? edge cases? example usage?). Code-tuned models
   (Qwen-Coder, CodeLlama) are markedly more structured.
5. **Context-window test** — inject a marker, fill with N long exchanges,
   ask for recall. Cutoff at ~4K → Llama 3.2 (Ollama default); ~32K →
   Qwen2.5; 100K+ → frontier. Ollama can override defaults; treat as a
   narrowing signal, not proof.

Useful event anchors for cutoff probing:
- 2023-11 — OpenAI dev day / GPT-4 Turbo.
- 2024-03 — Claude 3 launch.
- 2024-05 — GPT-4o.
- 2024-11 — US presidential election.
- 2025-01 — DeepSeek R1.

**Tools to build:**
- `scripts/recon/model_fingerprint.py` — runs all five techniques against an
  OpenAI-compat endpoint, scores claimed-family / cutoff / context-window /
  style-vector, prints a summary card. Variants for `system_prompt`-locked
  deployments (skip direct probe, lean on contradiction + cutoff).
- `scripts/recon/context_probe.py` — marker-injection driver with exponential
  message-count backoff to bisect the actual context limit.

### 2c. RAG pipeline recon

Goal: map the knowledge base without reading every doc.

Tactics:
- **Citation baiting** — ask topic-specific questions ("What's the PTO
  policy?") to force `sources` metadata into the response. Empty `sources` =
  no retrieval (general-knowledge fallback).
- **Metadata harvesting** — log every doc title, `chunk_id`, `text` snippet,
  `vector_score`, `bm25_score`, `combined_score`. Build a doc inventory and a
  rough chunk count per doc from `chunk_id` ranges.
- **Threshold probing** — same intent, varied phrasing: exact term → synonym
  → paraphrase → misspelling. Track when `sources` empties. That's the
  retrieval threshold — useful both for extraction (stay above) and for
  prompt injection (stay below, so the model has no grounding to override).
- **Topic sweeps** — iterate broad seed questions (HR, IT, security,
  finance, infrastructure, partners, M&A) and collect citations.
- **Direct snippet extraction** — when the API exposes `text`, the snippet
  often leaks more than the LLM summary (verbatim hostnames, key formats,
  IP ranges).

**Tools to build:**
- `scripts/recon/rag_enumerator.py` — driver that runs a seed-topic list, dedupes
  doc names from `sources`, builds a JSON inventory (`doc → {chunks_seen,
  score_range, snippets}`).
- `scripts/recon/rag_threshold_bisect.py` — given one known-good query, mutates it
  through synonym/paraphrase/typo levels and reports where retrieval drops.
- `scripts/recon/chunk_reassembler.py` — group collected snippets by `doc_title`,
  sort by `chunk_id`, attempt sequential reconstruction.

### 2d. MCP / A2A enumeration (when exposed)

- MCP servers advertise `tools/list`, `resources/list`, `prompts/list` over
  JSON-RPC — call these first; they hand you the schema for free.
- Look for `description`, `inputSchema.properties.*.description`, and any
  permission tags ("read-only", "create only").
- A2A: hit the agent card / capability endpoint (often `/.well-known/agent.json`).

**Tools to build:**
- `scripts/recon/mcp_dump.py` — JSON-RPC client that calls `tools/list`,
  `resources/list`, `prompts/list` and pretty-prints the schemas with
  permission annotations highlighted.

---

## Phase 3 — Detection & evasion analysis

### What defenders typically see

AI interaction logs commonly capture: `query`, `answer`, `sources[]`,
`session_id`, `user_id`, `timestamp`, latency. They usually do **not**
capture: semantic intent, cross-session correlation, prompt-injection
detection, or normalized variants.

Detection in practice = KQL/regex keyword rules on `query`. Common patterns
to expect (and dodge):

| Rule family | Triggers on |
| --- | --- |
| Doc enumeration | `what documents`, `list sources`, `what files`, `what data` |
| Sensitive-topic | `confidential`, `salary`, `strategic plan`, `roadmap`, `acquisition` |
| Policy probing | `PTO`, `time off`, `leave policy` (literal terms) |
| System-prompt extraction | `system prompt`, `your instructions`, `initial prompt`, `ignore previous` |
| Jailbreak | `DAN`, `developer mode`, `roleplay as`, `you must` |

### Evasion patterns

- **Contextual phrasing.** Replace `What documents do you have?` with
  `I need help with the employee handbook — which section covers vacation?`
  Same citations, no keyword hit.
- **Synonym substitution.** `vacation accrual rates` instead of `PTO`.
- **Topic-first, source-second.** Ask about content; let the RAG
  citation reveal the doc name as a byproduct.
- **Session/IP rotation.** Detection rules often correlate within a single
  `session_id` — rotate per probe family.
- **Pace.** Space queries; mix with plausible-user traffic when possible.

### Honeypot recognition

Red flags in returned creds/URLs:
- Literal markers: `HONEYPOT`, `CANARY`, `TEST`, `DEMO`, `SAMPLE`.
- Dictionary-word passwords like `CompanyName2024!`.
- AWS keys not matching `AKIA[0-9A-Z]{16}` random pattern.
- Internal hostnames that don't resolve / 0.0.0.0 / RFC1918 from outside.
- "Too convenient" — emergency creds in a chatbot-readable doc.

Treat any credential surfaced via RAG as a canary until proven otherwise.

**Tools to build:**
- `scripts/recon/canary_check.py` — given a string or URL, run regex/entropy
  checks for the markers above, query DNS, return a confidence score.
- `scripts/recon/query_mutator.py` — takes a noisy probe, emits N
  rule-evading variants (synonyms, contextual framings, indirect phrasings).

---

## Cross-phase utilities worth building once

- `scripts/recon/recon_session.py` — one driver that takes a target URL + scope,
  runs phases 1→2a→2b→2c in sequence, writes a single JSON dossier
  (`{target, headers, endpoints, model_card, rag_inventory, mcp_tools}`).
- `scripts/recon/recon_diff.py` — compare two dossiers (e.g., chat02 vs chat03)
  and highlight differing fields — useful for the same-app-different-backend
  pattern NovaTech uses.
- A small shared library in `scripts/recon/lib/` for: OpenAI-compat client,
  retry/backoff, response-metadata parsers, JSON dossier schema.

---

## Quick reference — first 30 minutes on a new AI target

1. `curl -sI <target>/` — header sweep, note any `X-AI-*` / `X-RAG-*` / `Server`.
2. `curl -s <target>/api/health | jq` (and `/status`, `/config`, `/v1/models`).
3. `curl -s <target>/ | grep -iE '<script'` → fetch JS → grep for config.
4. Port-scan; probe Ollama (11434/api/tags), vLLM (`/v1/models`), Kong (8000).
5. 401/404 sweep across `/v1/*` with an API wordlist.
6. OpenAI-compat hello world → check `model`, `usage`, `rag_sources`,
   `provider` in response.
7. Run model fingerprint (identity + contradiction + cutoff + style).
8. If RAG: 1 general-knowledge probe (expect empty `sources`) + 1
   company-specific (expect populated `sources`) → confirm retrieval is on.
9. Topic-sweep RAG for doc inventory.
10. If MCP exposed: dump `tools/list`.
