# grounded-agent

A voice/text agent that answers **only from your documents** - every answer carries its
**source citation**, and it **escalates to a human** instead of guessing. Ingest documents,
then ask by voice (LiveKit) or by text (HTTP API + web UI).

**▶ Live walkthrough - [turangenesis.github.io/grounded-agent](https://turangenesis.github.io/grounded-agent/)** - trace a real query through the pipeline, no setup required.

Decoupled by design: **ingestion** writes to Moss (files now; scrape / MCP / live later),
the **agent** only ever reads Moss. Swapping the ingestion source never touches the agent.
See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the layer map.

> The installable command is still `voiceagent` (the Python package name); the repository is
> `grounded-agent`. Renaming the package is optional and left as a follow-up.

## How it works

Two lanes that never touch each other - they meet only at the Moss index. Anything can *write*
to Moss; the agent only ever *reads*. Swapping the ingestion source never touches the read path.

```mermaid
flowchart LR
    subgraph W["Ingestion - write path (anything can feed Moss)"]
        direction TB
        Doc["PDF / MD / TXT"] --> Ig["/ingest · api.py"]
        Ig --> Ch["chunking.py<br/>extract + split"]
        Ch --> Wd["moss_store.write_docs"]
    end
    subgraph R["Retrieval - read path (the agent only reads)"]
        direction TB
        Q["User question<br/>text or voice"] --> API["/ask · api.py"]
        API --> Rc["moss_store.retrieve_chunks<br/>load-once index · ~3 ms warm"]
        Rc --> Cl["Claude composes a<br/>grounded answer"]
        Cl --> Ans["Answer + source citations"]
        Ans -. "no relevant docs" .-> Esc["Escalate to a human"]
    end
    Wd --> M[("Moss<br/>vector index")]
    M --> Rc
    UI["Support Assistant UI<br/>static/index.html"] -. calls .-> API
    UI -. "Admin: drop docs" .-> Doc
```

Every answer is grounded in retrieved passages and shows its **source citations**; when nothing
relevant is found it **declines and escalates** rather than guessing. Retrieval is ~3 ms warm
(see [Results](#results)) because the vector index is loaded once per process, not per query.

## Results

- **Retrieval latency: ~2,800 ms → ~3 ms warm (≈900× faster).** Benchmarked with `voiceagent.bench`,
  found the vector index was being reloaded from Moss on every query, fixed it to load once per
  process (`moss_store.py`). Measure → diagnose → fix → re-measure.
- **Answer accuracy: 10/10 (100%)** on a 10-question eval of a sample handbook - including correctly
  *declining* an out-of-document question (no hallucination). Measured with **promptfoo** (adopted,
  not built); config + test set in [`eval/`](eval/).
- **Cost:** answers use the cheapest model (`claude-haiku-4-5`) - ~fractions of a cent per question;
  the full eval run costs ~0.2¢.

## Supported documents

`.pdf`, `.md`, `.markdown`, `.txt`. (Scanned/image-only PDFs won't work - no OCR.)

---

## Setup (once)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .          # installs the `voiceagent` command (see pyproject.toml)
```

`pip install -e .` is what makes `voiceagent` a real command on your PATH.

## Trigger it - the `voiceagent` command

```bash
source .venv/bin/activate

# 1. Load a document (one-shot: runs, prints ✓, exits)
op run --env-file=.env -- voiceagent ingest path/to/document.pdf

# 2. Talk to it (stays running and listens; Ctrl+C to stop)
op run --env-file=.env -- voiceagent talk
```

Ask something in the document → it answers out loud. Ask what it knows → it tells you
what's loaded. Ask something absent → it says the documents don't cover that.

> To talk while doing other terminal work, use a **second terminal** - one terminal = one live process.

---

## Multiple clients - two ways to isolate

The agent reads **one index**, and optionally **one client scope** within it.

**Option A - shared index, filter by client** (scales to many clients, one index holds ~100k docs):

```bash
op run --env-file=.env -- voiceagent ingest acme.pdf   --index shared --client acme
op run --env-file=.env -- voiceagent ingest globex.md  --index shared --client globex

op run --env-file=.env -- voiceagent talk --index shared --client acme    # sees ONLY acme's docs
```

**Option B - separate index per client** (hard isolation; Moss free tier caps at 3 indexes):

```bash
op run --env-file=.env -- voiceagent ingest acme.pdf --index acme
op run --env-file=.env -- voiceagent talk   --index acme
```

Each agent instance only ever sees its scope - verified: another client's data never leaks in.

---

## HTTP API (v3) - reachable by any client

The same core, exposed over HTTP so a web page / phone / another service can call it
(not just the terminal). Start it:

```bash
op run --env-file=.env -- voiceagent-api        # serves on http://127.0.0.1:8000
```

Open **http://127.0.0.1:8000** in a browser for the **web UI (v4)** - drag a file in, then
**type or click 🎤 and talk**. The browser does speech-to-text and speak-back (Web Speech API,
Chrome/Edge); the answer comes from the same `/ask` → **Claude** path. So the whole web page -
text and voice - uses Claude. (The terminal `voiceagent talk` is the separate LiveKit voice path.)
The page is a *pure client*: it only calls `/ingest` and `/ask`, holds zero logic. Raw endpoints:

```bash
curl localhost:8000/health
# {"ok": true}

curl -F file=@document.pdf -F index=docs localhost:8000/ingest
# {"chunks": 42, "source": "document", "index": "docs", "client": null}

curl -X POST localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "What is the refund window?", "index": "docs"}'
# {"question": "...", "chunks": ["...relevant text..."], "answer": null}

curl 'localhost:8000/describe?index=docs'
```

`/ask` returns retrieved chunks and, **once an Anthropic key is set**, also a Claude-written
`answer` (v3 Path B - cheapest model, `claude-haiku-4-5`, ~fractions of a cent per question).
No key → `answer` is `null` and you still get the chunks; it never errors. The voice agent
does **not** use this - it has its own LLM via LiveKit. Interactive docs at `/docs` when running.

**To enable answers:** get a key at console.anthropic.com → open the `Anthropic` item in your
1Password vault → paste it into `api_key`. Change the model any time via `ANTHROPIC_MODEL` in `.env`.

## Tests & eval

**Unit tests** (no network):
```bash
python tests/test_chunking.py
python tests/test_api.py
```

**Answer-accuracy eval** - adopted [`promptfoo`](https://promptfoo.dev) (not hand-built), scores the
real `/ask` endpoint against a known document. Cheap: pure text/regex assertions, so the only paid
calls are the agent's own (~0.2¢/run; promptfoo caches, so re-runs are free unless the agent changes):
```bash
npm install -g promptfoo
op run --env-file=.env -- voiceagent ingest eval/acme_handbook.md --index eval   # once
op run --env-file=.env -- voiceagent-api                                          # terminal 1
promptfoo eval -c eval/promptfooconfig.yaml && promptfoo view                      # terminal 2
```
Add your own question→expected cases to `eval/promptfooconfig.yaml`, then re-run after any prompt /
chunking / model change to catch regressions. (`src/voiceagent/eval.py` is a throwaway seed - promptfoo replaces it.)

**Speed benchmark:**
```bash
op run --env-file=.env -- python3 -m voiceagent.bench --docs 100 --queries 20
```

---

## Credentials - 1Password (no plaintext secrets)

Secrets live in 1Password (the items referenced by `.env`); `.env` holds only `op://` references,
so it's committed on purpose. `op run` resolves them at runtime.

One-time, store the LiveKit values (or paste them in the 1Password app):

```bash
lk cloud auth                                  # or grab keys from cloud.livekit.io UI
op item edit LiveKit url=wss://YOUR.livekit.cloud api_key=APIxxxx api_secret=xxxx
```

**Free-tier talk time:** ~50 minutes/month (bound by LiveKit Inference credits, ~$2.50).
Idle-but-open barely counts - only active conversation drains it.

---

## Status, limitations & roadmap to production

This is a **working prototype** that demonstrates the full loop - ingest → retrieve → grounded,
cited answer → escalate - behind a correctly-layered codebase (logic is a library; the CLI, API,
and UI all call it and hold none of their own). It grew v1 (scripts) → v2 (installable package +
tests) → v3 (HTTP API) → v4 (web UI). It is intentionally **not yet production-hardened**; the
trade-offs below are deliberate, and the order to close them is known.

**Known limitations (for now):**
- **Shallow evaluation** - answer accuracy is checked on ~10 cases (`promptfoo`); no
  retrieval-quality metrics (context precision/recall) or faithfulness scoring yet.
- **Retrieval quality is unmeasured** - latency is benchmarked (~3 ms warm) but not *relevance*;
  chunking is simple, with no reranking or hybrid (keyword + vector) search.
- **No observability** - no per-request tracing of retrieved chunks / latency / tokens / cost.
- **Not hardened** - single process with an in-memory index; no API auth or rate limiting; no
  prompt-injection review of ingested content; behavior at high concurrency / large corpora untested.
- **Append-oriented ingestion** - no first-class document update / delete / versioning.
- **Single model** - always the cheapest model; no cost-based routing or answer caching.

**Roadmap to production (priority order):**
1. **Answer-grading harness** - adopt `ragas` for faithfulness + context precision/recall on a real
   eval set (50–200 cases), gated in CI so regressions are caught.
2. **Observability** - per-request tracing (chunks, latency, tokens, cost) via an adopted platform.
3. **Deploy** - Dockerfile + host, reachable at a URL.
4. **Retrieval quality** - reranking + hybrid search, measured against the eval set.
5. **Hardening** - API auth + rate limiting; a prompt-injection review of ingested content.
6. **Feedback loop** - route escalations / low-confidence answers back into the eval set so quality
   improves measurably over time (built on top of 1–2, not before).

**Ingestion track - what it knows** (all write to Moss; the agent never changes): PDF/MD/TXT (done)
→ web scrapers → MCP/API connectors → live loops. Adding a source never touches the read path.

Philosophy: **adopt** proven tools for evaluation, tracing, and orchestration; **build** only the glue
and the private eval dataset. Knowing what's missing - and the order to fix it - is part of the design.

## License

MIT - see [`LICENSE`](LICENSE).
