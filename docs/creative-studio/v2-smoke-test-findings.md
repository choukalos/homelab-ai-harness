# STATIC SAINTS v2 smoke test — issue log & root causes

> Issue log from chuck's watch of the v2 validation run (M3 creative-layer
> validation, task #49, project `static_saints_action_v2`).
> **Verdict: NOT ACCEPTED** (chuck, 2026-12-06 — "still super crappy video").
> The v2 rework (narrative spine, continuity ledger, motion-source rules,
> screen-direction lock) improved shot *design* but the run confirms the
> remaining failures are at the **keyframe-composition and I2V-execution
> layers**, plus a QC gate that only checks plumbing.

## Run facts (evidence)

- Project: `static_saints_action_v2` ("STATIC SAINTS — Rooftop Maglev
  Chase v2", status `storyboard_approved`, 53 assets on NAS).
- GPU ledger (durable): 21 keyframe jobs (`images_edit`, qwen21, most with
  2 character/env references), 16 hero clips (`wan2.2-14b-i2v-gguf-q8`,
  49–81 frames @ **16 fps**, several with FLF2V end-frame anchors), 2 final
  assembles, 9 final-QC jobs (montage + head/tail frame extracts).
- Final artifact: `media_jobs/3694eb331786/final.mp4` — 33.9 s, 1280x720,
  **16 fps**, h264, 28.2 MB (v1 was 38.5 s @ 24 fps).
- Shot plan: 10 shots / 4 beats, screen-direction lock, continuity ledger
  (`storyboard/continuity-ledger.md`), per-shot ledger refs. Shotplan was
  saved with **10 schema warnings** — motion verbs inside static
  keyframe prompts on every single shot (dive/leap/reach/moving) — i.e. the
  keyframes were authored as action *moments*, not static compositions.
- Final QC gate that ran: deterministic only (black head/tail + duration).
  It PASSED. Everything below passed that gate.

## Issue-by-issue (chuck's watch → shot mapping → root cause)

### 1. Villain and hero too close together in several shots — BUG (ledger violation)

- Where it should be far apart: sh02 (cleaner specified as "far ahead of
  him at the screen-right edge … small silhouette"), sh01 (establishing —
  figures in the mid-ground third), sh06 (pursuit, Voss *gaining ground*
  but still separated).
- What the ledger required: `L-b01-pos` / `L-b02-pos` — cleaner ahead,
  pursuit gap explicit. The keyframe prompts said so in text.
- Root cause: **image-edit composition ignores relative distance/scale.**
  When both characters are passed as references, the edit composites them
  at comparable scale and proximity regardless of the text distance spec.
  No deterministic check existed for inter-character spacing, and the
  vision QC was montage-level only.
- Note: close proximity IS intentional in exactly two shots — sh08 (stops
  at arm's reach at the lip) and sh09 (the catch). Those were fine; the
  bug is proximity leaking into shots that require a pursuit gap.

### 2. Red-visor figures in the rooftop chase — INTENTIONAL (design), with a drift caveat

- The red visor is the **cleaner's canonical identity lock** (ledger
  `L-CLEAN-ID`): "full-face polished-chrome mask with a narrow red visor"
  — he is the thief of the SAINT chip, on screen from sh01 onward. Every
  visor shot is the same character by design.
- Caveat worth checking on rewatch: if the visor figures read as
  *different people* between shots, that is identity drift from the
  reference-composited keyframes (same failure class as v1's wardrobe
  drift) — the design is right, the consistency wasn't locked.

### 3. Pixilated / fuzzy scenes — PARTLY intentional style, PARTLY real quality regression

- Intentional: the style block mandates "film grain, neon halation, heavy
  blacks" — grain and halation are the gritty-90s look.
- NOT intentional / real regressions:
  - **16 fps output.** Every hero clip generated at 16 fps and the
    assembly kept 16 fps (v1 ran 24 fps). At 720p this is the single
    biggest contributor to the "crappy" feel.
  - **GGUF q8-quantized wan2.2-14B** — quantization artifacts + soft
    detail; 49–81-frame clips (~3–5 s) leave little temporal budget.
  - Motion verbs baked into keyframe prompts (10/10 schema warnings) make
    the edit model draw smeared mid-motion poses — the starting frame of
    each clip is already mushy before I2V runs.
- Fixable with: 24 fps generation (or RIFE-style interpolation at
  assemble), less-quantized model where VRAM allows, static (non-motion)
  keyframe prompts per the schema rule the shotplan itself violated.

### 4. Arm-grab / chip-recovery motion not fluid, not realistic — KNOWN-HARD, mis-scoped

- Where: sh09 (chrome LEFT arm catches the cleaner by the throat, FLF2V
  end-frame anchor) and sh10 (macro: chip + data-jack transferred between
  two chrome hands).
- Root causes:
  - **Two-character physical contact is at the edge of wan14b's reliable
    range** — the motion-source rule was followed on paper but the beat
    chosen is one the model cannot deliver; the rule needs a hard "contact
    and hand-to-hand object transfer are out of scope for I2V" clause,
    not a judgment call.
  - **FLF2V end-frame anchoring produces stiff interpolation**: when start
    and end keyframes are two different poses, the model rubber-bands
    between them instead of performing the action.
  - sh10's hand-to-hand pass is the classic object-permanence failure:
    the chip morphs, fingers merge, nothing reads as "handing over".

### 5. End sequence misreads — "two bad guys, one choking the other, hero looks like he wants a handshake"

- What was scripted (sh09→sh10): Voss (hero) pins the cleaner by the
  throat at the tower lip → cleaner releases → Voss's chrome hand recovers
  the chip. One hero, one villain, clear turn.
- What chuck read: two villains fighting, hero approaching to shake hands.
  Three distinct failures:
  1. **Hero readability** — Voss (dark wet coat, chrome arm) doesn't read
     as the protagonist against the darker cleaner; nothing in the frame
     language marks him as POV. Combined with issue #1 (bad spatial
     grammar), the chase geometry stopped telling us who hunts whom.
  2. **The catch shot is ambiguous** — a choke between two dark figures at
     16 fps in rain reads as brawl-between-unknowns, not rescue/recovery.
  3. **Cut semantics** — sh09 (throat) hard-cut to sh10 (two hands
     meeting over an object) reads as a *handshake*. The insert needs a
     bridging beat or reframing (e.g. cleaner's hand opening, chip falling
     into Voss's palm — one receiver, clear ownership transfer).

### 6. QC gate found none of this — PLUMBING-ONLY GATE

- The deterministic final QC (black head/tail, duration) is exactly the
  v1 lesson and it works — but it only proves the file is well-formed.
- The montages were generated (3 rounds) but there is no **narrative-
  readability vision gate**: nobody (human or model) checked "does a cold
  viewer know who the hero is, who chases whom, and what the beat means?"
- The shotplan's own schema warnings (motion verbs in keyframe prompts)
  were recorded and then ignored — warnings with no enforcement are
  decoration.

## Improvement backlog (skill/pipeline layers)

| # | Layer | Change | Addresses |
|---|-------|--------|-----------|
| 1 | media-storyboard | Reference-composition rule: when both characters appear, spec must state scale separation ("foreground large / background silhouette") AND the keyframe must pass a vision check for inter-character distance before hero spend | #1 |
| 2 | media-storyboard | Hard out-of-scope list for I2V: two-character contact, hand-to-hand object transfer, choking/grapple — restructure beats (solo action + reaction cutaway; object drop, not hand-off) or use freeze/still + caption | #4, #5 |
| 3 | media-storyboard | Keyframe prompts must be static compositions — make the existing motion-verb schema warning a hard gate, not a warning | #3 |
| 4 | media-film / assemble | 24 fps pipeline: generate at 24 or interpolate at assemble; stop shipping 16 fps | #3 |
| 5 | media-film / QC | Add a narrative-readability vision gate to final QC: cold-viewer read of hero/villain identification, pursuit direction, beat meaning — on the montage, before publish | #5, #6 |
| 6 | media-film | Protagonist readability: hero framing/lighting conventions (mark the POV character: lighter key on face, consistent screen side) in the continuity ledger | #5 |
| 7 | creative-regression | Add v2 challenge to the fixed set (two-character pursuit + contact beat) so these regressions are measured, not discovered by chuck's watch | all |

## Status

- v2 verdict: **rejected** (chuck). v1 verdict stands as the baseline:
  `smoke-run-closeout.md` §M3.
- Next visual production run should not start until backlog items 1–5 land
  in the skills (they are cheap: prompt/rule/gate changes, no new infra).