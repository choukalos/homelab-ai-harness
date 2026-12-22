# Model routing (LiteLLM proxy)

All creative LLM calls go through `tools/llm_call.py` — never through the
session's own model. This keeps writer/critic separation real (different
backends, not just different prompts) and makes spend attributable.

## The models

| Alias | Backend | Role | Notes |
|---|---|---|---|
| `matrix-copywriter` | gemma4:31b, matrix GPU 1 (Ollama) | **Writer** — S1, S3–S7, S9 | reasoning model; XOR-tenant with the media pipeline (below) |
| `matrix-main` | nemo chonk 95B mxfp4, Basalt (matrix GPU 0) | **Critic** — S2, S8, S10 + reader personas | different family from the writer; verify reasoning budget at the v2 baseline |
| `matrix-main-fast` | same Basalt backend, thinking off | Extraction, tagging, bible maintenance | cheap path |

## Usage

```bash
python3 agents-skills/story-studio/tools/llm_call.py \
  --model matrix-copywriter \
  --system "You are the narrative writer. Follow the scene spec exactly." \
  --prompt prompts/draft-ch01.md \
  --max-tokens 8000 \
  --out drafts/ch01.md
```

- `--prompt` / `--system`: file path or inline string.
- `--max-tokens`: default 8000. **Never go below ~2000 for creative
  output** — see the gemma gotcha below.
- `--out`: writes the content to a file (the artifact). Stdout always
  gets a JSON report: `{ok, model, content_length, usage, retries, error}`.
- Exit 0 = ok, 1 = failed (read the `error` field).

## Proxy facts (verified 2026-11-29)

- Base URL: `http://192.168.4.54:4000` (LAN IP — the port is published on
  the LAN, **not** 127.0.0.1). `llm_call.py` tries `localhost:4000` first,
  then the LAN IP; override with `LITELLM_BASE_URL`.
- Key: `LITELLM_KEY_INTERNAL` (from `/home/chuck/homelab/.env` — the
  script loads it if the env var isn't set). This key has access to all
  four LLM aliases.
- Timeout: 300 s per call (cold loads + long generations).

## The gemma gotchas (matrix-copywriter)

1. **Reasoning model with short budgets → empty content.** Verified:
   `max_tokens: 20` → empty `content` (the text lands in the reasoning
   field). `llm_call.py` defaults to 8000 and reports the reasoning
   length when content comes back empty — if you see empty content, raise
   `--max-tokens`, don't retry blindly.
2. **Cold load 10–46 s** after the 5-min idle-unload. The first call in a
   session is slow — that's normal, not a failure.
3. **XOR with the media pipeline (GPU 1):** the copywriter cannot load
   while ComfyUI is hot, is **evicted when a media job starts**, and
   serves CPU-offloaded at ~2.5 tok/s while a render holds GPU 1.
   **Scheduling rule:** before a heavy writing stage (S7 drafts, S1
   portfolio), check `media_queue_status`. Never assume a slow response
   is a hang — check the queue first. If the queue is busy, run the stage
   **degraded in time-boxed chunks** (the protocol below) — do not
   default to waiting or switching the writer model.

## The degraded-writer protocol (time-boxed chunks)

When the queue is busy (or the first call times out at 300 s), the writer
is CPU-offloaded at ~2.5 tok/s — a whole-chapter call (8000 tokens) will
never fit the 300 s budget. **Do not wait for a slot and do not switch the
writer model mid-stage** (voice consistency). Run the stage degraded in
time-boxed chunks instead. Proven on the M2 smoke run (2026-11-29, task
#25): 3× 300 s timeouts on the full-chapter call, then per-act chunks
completed the draft while the queue stayed busy — degraded = slow, not
broken.

1. **Split the stage into chunks** — per act, or per scene block of
   ~500–1500 words. Each chunk prompt names its exact scope: "WRITE ACT 1
   ONLY (scenes CH01-SC01..SC03, ~800 words total). Continue from:
   <last line of the previous chunk>."
2. **Size `--max-tokens` to the chunk** — ~2× the word target, not the
   stage default.
3. **State file after every chunk** (crash-proofing): append the chunk
   path + word count to the stage's state file. A restart resumes at the
   first missing chunk — chunks are files, so re-running one overwrites
   its own file only (idempotent).
4. **Bounded calls + heartbeat** — each chunk is one `llm_call.py` call
   inside the 300 s budget; for background calls, monitor with a
   heartbeat loop (`sleep 280; ps -p $PID`) so a stuck call is detected,
   not discovered.
5. **Retry the same chunk on timeout** (≤3×); if a chunk still fails,
   split it in half — do not abandon the chunk.
6. **Concatenate in order** — the stage artifact is the ordered
   concatenation of the chunks; chunk boundaries are invisible to the
   critic (S8/S10 consume the whole).
7. **Record the degradation** — note in the stage artifact header: "written
   degraded (queue busy), N chunks, ~X s each". Spend and wall-time are
   what they are; the point is the stage completes on the right model.

Budget: a 3-act draft ≈ 3–6 chunks ≈ 30–60 min of wall-time at ~2.5 tok/s.
Keep the run moving. Last resort only (a multi-hour render ahead and the
stage too big to chunk within a sane budget): wait for a slot. Do not fall
back to `matrix-main` for writing: it is the critic and using it for both
roles would violate the independent-critique rule.

## Critic prompts (matrix-main)

The critic gets a **different system prompt** than the writer — critique
stance, not creation stance:

- S8 editorial report: "You are a developmental editor. You did NOT write
  this. Find what doesn't work: weak characterization, predictable
  plotting, poor pacing, emotional flatness. Be specific: quote the text,
  name the problem, propose the fix. Do not rewrite it. Do not be
  polite about mediocrity."
- S10 continuity: "You are a continuity editor. Check the draft against
  the canon ledger and scene specs. Report contradictions, knowledge
  leaks, timeline errors, and broken promises. Cite scene ids."
- Reader personas (S8, separate calls): see
  `agents-skills/story-doctor/references/scorecard.md`.

The critic's output is an **artifact** (`critiques/ch<N>.md`), not a
chat reply — the revision stage (S9) consumes it as input.
