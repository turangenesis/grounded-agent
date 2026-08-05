# Architecture

## The one rule

**Logic is a library. The CLI runs it. (Later: an API runs it; a UI only calls the API.)**
Nothing above the core talks to Moss or LiveKit directly.

## Layers

```
PRESENTATION            ┌─────────────────────────────────────────┐
(client, no logic)      │  static/index.html → drag-drop + ask      │  ← v4: only calls the API
                        └──────────────────┬──────────────────────┘
                                           │ fetch /ingest, /ask
                        ┌──────────────────┴──────────────────────┐
INTERFACE               │  cli.py  → `voiceagent ingest / talk`     │
(how you run it)        │  api.py  → HTTP: /health /ingest /ask ... │
                        └──────────────────┬──────────────────────┘
                                           │
OPERATIONS              ┌──────────────────┴──────────────────────┐
(the two things it does)│  ingest.py (write)     agent.py (read)   │
                        └──────────────────┬──────────────────────┘
                                           │
CORE                    ┌──────────────────┴──────────────────────┐
(pure-ish logic)        │  chunking.py     moss_store.py  config.py│
                        └──────────────────┬──────────────────────┘
                                           │
EXTERNAL                        Moss (retrieval)   LiveKit (voice)
```

- **`chunking.py`** — pure text extraction + chunking. No network. Unit-tested (`tests/`).
- **`moss_store.py`** — the *only* place that reads/writes Moss. Both write and read go through it.
- **`config.py`** — env-driven settings (index name, client scope, models).
- **`ingest.py`** — document → chunks → `moss_store.write_docs`.
- **`agent.py`** — LiveKit agent; its tools call `moss_store.retrieve_texts` / `describe`.
- **`cli.py`** — the `voiceagent` command; thin, just parses args and calls the above.
- **`api.py`** — the `voiceagent-api` HTTP server (FastAPI); thin, each endpoint calls the core. Holds no logic. Also serves the UI at `/`.
- **`static/index.html`** — the v4 web UI. A pure client: `fetch('/ingest')` + `fetch('/ask')`, zero business logic. Proof of the rule.
- **`eval.py`** — retrieval eval scaffold; scores an ingested index against known Q/expected pairs.

## Ingestion ⟂ retrieval (decoupled on purpose)

Anything can *write* to Moss (PDF now; scrape / MCP / live loop later). The agent only ever
*reads* Moss. Swapping the ingestion source never touches `agent.py`. They meet only at an
**index name** (and optionally a `client_id`).

## Multi-client model

Two ways to isolate clients — pick per situation:

| Approach | How | When |
|---|---|---|
| **Separate index** | `--index acme` | few clients; hard isolation (Moss free tier caps at 3 indexes) |
| **Shared index + filter** | `--client acme` → tags docs `client_id`, query filters on it | many clients in one index (~100k docs) |

`moss_store.query_docs` applies the filter server-side by loading the index locally first
(Moss only honors metadata filters on loaded indexes).

## Roadmap

Two independent tracks that meet only at the Moss index. The **agent track** deepens *how you reach
the knowledge*; the **ingestion track** widens *what it knows*. Changing one never touches the other.

### Agent track — how you reach it
- **v2 (done):** installable `voiceagent` command, `src/` package, multi-client, eval + tests.
- **v3 — HTTP API (done):** `api.py` (FastAPI) over the same core — `GET /health`, `POST /ingest`,
  `POST /ask`, `GET /describe`, served by `voiceagent-api`. Reachable by any client (a web page, a
  phone, another system), not just the terminal. `/ask` returns the retrieved passages and, when an
  Anthropic key is present, a Claude-composed answer grounded in those passages (degrades to raw
  passages otherwise).
- **v4 — Web UI (done):** `static/index.html`, served at `/`, that *calls* the v3 API. Framed as a
  support assistant: ask by text or voice, answers carry **source citations**, and out-of-scope
  questions **escalate to a human** instead of guessing. Zero business logic in the UI.

**Next:**
- **Deploy** — a Dockerfile + host so the agent is reachable at a URL (CI already runs the tests on
  every push/PR via `.github/workflows/ci.yml`).
- **Answer-grading harness** — adopt an industry-standard RAG-eval tool (e.g. `ragas`) to score
  **faithfulness** (is the answer supported by the retrieved sources — the citations make this
  measurable), **context precision/recall**, and consistency across runs; wire it into CI so every
  change is graded. (An offline answer-accuracy check already exists via `promptfoo` in [`eval/`](eval/).)
- **Browser voice UI** — a LiveKit token endpoint as an alternative voice front door.

### Ingestion track — what it knows (all write to Moss; the agent never changes)
- PDF / MD / TXT — **done**
- Web scrapers / crawlers (on-demand or continuous) → Moss
- MCP / API connectors (pull from external systems) → Moss
- Live loops (watch a source, keep Moss fresh) → Moss

Anything can write to Moss; the agent only ever reads. Adding an ingestion source never touches `agent.py`.

## Design principles

- **Adopt proven tools; build only the glue.** Retrieval (Moss), voice (LiveKit), and answer
  composition (Claude) are adopted, not reinvented — the engineering value is in *how* they're wired.
- **Measure, don't guess.** Performance and accuracy claims are backed by a number from a benchmark or
  an eval, not an assertion — e.g. the ~900× warm-retrieval speedup found by profiling (see the
  Results section in the README).
