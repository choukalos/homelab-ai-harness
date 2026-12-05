# R15 — Comic OSS evaluation: TT_AutoManga + Krita AI Diffusion

Date: 2026-11-29
Status: **DECISION RECORDED — keep the PIL core, borrow specific ideas; adopt
neither stack** (one pass, timeboxed per the Creative Studio plan Q9)
Trigger: Creative Studio plan Phase 4 (P4) — evaluate open-source comic
tooling before building lettering/layout beyond the `comic-book` PIL core.
Source ask: `chatgpt_insights_comicbook_process.md` §6 (now R12) +
`docs/creative-studio/smoke-run-plan.md` (retired from repo root 2026-12-05) Phase 4.

## 1. Scope and method (what this evaluation is and is not)

Per the P4 locked boundary: the evaluation asks **"what ideas to borrow",
not "should we run their stack"** — Q4 already decided skills + store +
validator scripts over new MCP servers, and TT_AutoManga's 28-tool surface
is exactly the integration surface we are not adopting.

Method (one pass, 2026-11-29, from thor):

- **Verified from source, not from marketing:** both repos pulled and
  inspected directly (GitHub API + raw source): repo metadata (license,
  stars, last push), README, the actual MCP tool definitions
  (`backend/mcp_tools.py` — 28 tool functions counted), the actual REST
  route table (`backend/api/agent.py` — 30 routes counted), install
  requirements, and the security-relevant code paths.
- **Not done (declared, not skipped):** the 4-page sample render through
  each tool. TT_AutoManga needs a SwarmUI install + its own FastAPI service
  on the GPU host (matrix) plus shared-queue time; Krita AI Diffusion needs
  a GUI session (Krita is a desktop artist app — thor is headless, matrix
  has no display). Both exceed the one-pass timebox, and the decision below
  does not depend on the sample (see §5). A sample run remains a possible
  follow-up task on matrix if chuck wants a quality comparison — the PIL
  core is the fallback either way.

## 2. TT_AutoManga (`TTDiang2/TT_AutoManga`)

**What it is (verified from source, 2026-11-29):** an agent-first manga
production pipeline — "a story goes in; storyboarded, AI-illustrated,
lettered and exported manga pages come out." One project JSON is read and
written by both a React web UI and an AI agent (MCP / HTTP / CLI / agent
skill).

| Fact | Value (verified) |
|---|---|
| License | MIT |
| Community | 8 stars, single-maintainer; last push 2026-10-25 (active, small) |
| Stack | FastAPI backend `:5180`, React 19 frontend, **Pillow page renderer** (server-side, native CJK vertical typesetting), ReportLab PDF, ONNX Real-ESRGAN upscale |
| Image engine | **SwarmUI** (local, `127.0.0.1:7801`) — any SDXL/Illustrious/NoobAI (danbooru tags) or qwen-image (natural language) model; per-request model/LoRA/prompt-format overrides |
| LLM | any OpenAI-compatible endpoint (storyboard generation + prompt enhancement) |
| Agent surface | **28 MCP tools** (counted in `mcp_tools.py`), **30 REST endpoints** (counted in `api/agent.py`), CLI, `skills/manga-maker/SKILL.md` (agentskills.io format) |
| Tests / security | 129 backend tests; path-traversal / id-injection / **API-key masking** hardening "audited in a dedicated pass" (verified: `is_masked_api_key` on the settings write path, 404 guards on all id lookups) |
| Install | Python 3.10+, Node 20+, `pip install` + `npm install/build`; SwarmUI + LLM endpoint optional |

**Data model (the interesting part):**

- **Panel card:** scene, characters, dialogue (`"Name：line"` marks the
  speaker), shot type (wide / medium / close-up / ECU / splash), location.
- **Project-level continuity:** style profile, per-character prompt blocks,
  location blocks, story bible — injected into every generation for
  cross-chapter continuity.
- **Pages:** 27 built-in layout templates (manga / grid / hero / photo /
  webtoon long-strip / dynamic), custom row layouts, user-saved templates,
  page reorder, trapezoid frames for perspective.
- **Lettering:** automatic dialogue bubbles with **speaker detection** and
  opposite tails for two-speaker panels; slim balloons on close-ups;
  **style budget** — plain speech balloons by default, shout / whisper /
  narration as deliberate accents; SFX with stroke outline (era presets);
  narration caption boxes; native CJK vertical typesetting (≥5 glyphs per
  column enforced).
- **Assets:** per-panel generate/regenerate/upload, variants 1–4 with
  apply-what-you-like, fixed seeds, img2img chaining + mask inpainting for
  consistency/spot repairs, transparent-background overlays; **every PNG
  embeds its full generation recipe** (provenance in the file itself).
- **QC:** `render_preview` returns image content so a multimodal agent can
  see and QC its own pages; "mandatory visual QC loop."
- **Export:** PDF + ZIP in one call, page numbers (cover exempt), render
  scale up to 8× (4800×7200).

**What it is NOT:** no character consistency via reference images — its
consistency mechanism is rigid per-character prompt blocks (a weaker
approach than our 9-reference `media_edit_image` conditioning); no
approval-gate concept (its flow is agent-driven end-to-end — our Q7
storyboard/thumbnail gate has no analog); no NAS project store (local
`data/` directory); CJK/manga-first lettering (vertical typesetting is the
core; horizontal Western lettering is not the target).

## 3. Krita AI Diffusion (`Acly/krita-ai-diffusion`)

**What it is (verified from source, 2026-11-29):** a Krita Python plugin —
"Generative AI for Krita." A **human artist** paints in Krita and triggers
AI operations on selections/regions; the plugin talks to a ComfyUI backend
(auto-installed, existing, or remote).

| Fact | Value (verified) |
|---|---|
| License | GPL-3.0 |
| Community | ~11,000 stars, very active (last push 2026-11-26), maintained by Acly (interstice.cloud) |
| Requirements | Krita 5.2.0+ (desktop GUI), ComfyUI backend (local or remote), 6 GB+ VRAM recommended |
| Install | download plugin ZIP → Krita Tools ▸ Scripts ▸ Import Python Plugin |
| Features | inpainting via selections (generative fill/expand), live painting, upscaling to 4k/8k, ControlNet (scribble / line art / pose / depth / normals / segmentation), IP-Adapter (reference images, style/composition transfer, face swap), regions (per-layer text descriptions), job queue, history, presets |

**Assessment:** excellent, but it is an **artist-facing GUI tool, not an
agent pipeline.** No MCP/agent API, no project store, no lettering, no page
composition, no batch orchestration, no QC loop — the human in Krita is the
orchestrator. On a headless agent host (thor) or the GPU host (matrix, no
display) it cannot be run meaningfully.

The capabilities that matter to us (IP-Adapter reference/face-swap,
ControlNet pose, region-based prompting) **live in ComfyUI itself** — which
we already run on matrix. If pose or reference control becomes a gap in the
comic pipeline, the move is to add those ComfyUI nodes to the existing
pipeline, not to adopt the Krita layer.

## 4. Comparison against our stack

| Dimension | Ours (`comic-book` + `mcp_media`) | TT_AutoManga | Krita AI Diffusion |
|---|---|---|---|
| Image engine | Qwen-Image-2.1 via ComfyUI (`media_generate_image`) | SwarmUI — any SDXL/Illustrious/NoobAI or qwen-image | ComfyUI (SD/Flux/Illustrious) |
| Character consistency | **9-reference `media_edit_image` conditioning + identity re-anchoring** (proven on film) | rigid per-character prompt blocks | IP-Adapter (human-driven) |
| Lettering | deterministic PIL (`comic_text.py`) — model never renders text | PIL renderer + auto bubbles (CJK-first) | none (human paints) |
| Page composition | deterministic PIL (`comic_page.py` + PDF/CBZ) | 27 templates + PIL renderer | none (Krita canvas) |
| Layout gate | **thumbnail gate** (`comic_thumbnails.py`) — approved before panel spend (Q7) | none (agent runs end-to-end) | n/a (human decides) |
| Project store | NAS-canonical (`creative-studio/projects/<slug>/`) + job ledger | local `data/` JSON | none |
| QC | vision QC via `media_pull`/montage + per-page gate | `render_preview` agent-visible QC loop | human eye |
| Agent interface | skills + existing MCP (no new servers — Q4) | 28 MCP tools + 30 REST (a new service) | none |
| Lettering target | Western horizontal (4-color / superhero / GN) | CJK vertical-first | — |

## 5. Decision

**Keep the PIL core. Borrow four specific ideas. Adopt neither stack.**

1. **TT_AutoManga — borrow, don't adopt.** Its agent-first design is
   philosophically aligned with ours, and the MIT license is clean. But:
   (a) it is a separate FastAPI service + SwarmUI backend — exactly the
   "new MCP server / new infra" Q4 rejected; (b) its image path is not our
   Qwen-Image-2.1/ComfyUI pipeline, and its consistency mechanism (prompt
   blocks) is weaker than our reference-image conditioning; (c) its
   lettering is CJK/manga-first, not our 4-color/GN target; (d) 8 stars /
   single maintainer. The PIL core stays the deterministic half of the
   studio; the borrowed ideas below land as small, testable extensions of
   it.
2. **Krita AI Diffusion — not applicable.** Artist-facing GUI; no agent
   surface; cannot run headless. Its useful capabilities are ComfyUI nodes
   we can adopt directly if a gap appears (IP-Adapter / ControlNet pose).
   Recorded so we don't re-evaluate it.
3. **Borrowed ideas (tracked for the `comic-book` skill):**
   - **Panel-card field vocabulary** — scene / characters / dialogue
     (speaker-aware) / shot type (wide, medium, close-up, ECU, splash) /
     location. Adopt as the field set for the comic project's panel JSON
     (the thumbnail spec already carries most of it; shot-type taxonomy is
     the addition).
   - **Speaker-aware bubbles** — speaker detection + opposite tails for
     two-speaker panels + slim balloons on close-ups: a concrete,
     deterministic feature for `comic_text.py` (small, testable).
   - **Lettering style budget** — "plain speech balloons by default; shout /
     whisper / narration as deliberate accents": a discipline rule for the
     skill's lettering guidance (no code).
   - **Recipe in the file** — embed the generation prompt/seed/model into
     each panel PNG's metadata (PIL `info`) so a panel is self-describing
     even outside the project store (cheap provenance hardening; our
     store-level provenance stays the source of truth).
4. **4-page sample run: not performed** (declared in §1). Decision does not
   depend on it: the adoption question was already settled by Q4 (no new
   MCP servers) and the engine mismatch (SwarmUI vs our ComfyUI/Qwen-Image).
   If chuck wants a quality comparison, it is a follow-up matrix task
   (SwarmUI + TT_AutoManga, 4-page sample, one GPU session) — the PIL core
   is the fallback either way.

## 6. Plan update

`docs/creative-studio/smoke-run-plan.md` (retired from repo root 2026-12-05) Phase 4 carries this outcome: **keep PIL +
borrow ideas** (panel-card fields, speaker-aware bubbles, style budget,
recipe-in-PNG). The borrowed ideas are optional `comic-book` extensions —
none blocks the M1 smoke run.
