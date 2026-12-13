# dreamer: review write-time dedupe detection gap

- slug: tier2-dreamer-dedupe-detection-chuck-20261212
- date: 2026-12-12
- status: dismissed
- type: harness-behavior
- tier: 2
- source: memory_dreamer (memory dreaming loop — propose-only)
- target user: chuck
- scope: private

## What
Review the write-time dedupe/supersede detection (skills/runner/memory/policy.py: is_supersede / snapshot_is_restatement) — the dream pass found stored pairs the write-time guard should have caught. Any policy change is propose-only until a human applies it.

## Why (rationale + evidence)
write-time dedupe detection (policy.is_supersede) missed a stored pair — review the dedupe policy; any change is propose-only via proposals/

Evidence refs:
- 0114f871-ad67-4133-b207-61d52bbde8be
- 2966728d-3ffc-4abb-bcd2-7602c9e1bb93
- 45e08238-8136-442c-a075-d511fea6a7e4
- 4b14f019-bcf7-4d24-9870-e61894a2fcc6
- 7ff4ccc0-3d17-4d82-9082-2bf2b975bb10
- a8500869-c295-4452-8602-99b3f0d111d3
- b3030d8c-dbeb-4369-9acb-a9e26b8850e7
- bda15e71-d549-4b1c-b057-bf7065849d2c
- d71e9d5b-a5c1-4139-8624-d2ac1ad431e0
- e6f114a6-d420-4e2b-a012-153d82785599
- ebd20df4-eef5-40c9-ac33-054507bc9d2e
- 02c6413d-bbd7-4685-9703-43f891b77b99
- 2ea74cd9-1b28-44c1-9fc3-f5736d6c136e
- 4ec5c31a-88b9-4111-b56f-f15dc1c7f771
- 901620ca-a54d-4366-90a4-4f361657b576
- 9829dcae-9a03-4790-a789-e961dd64489d
- 0308e8e4-0453-44fc-bf20-8dfe37792dae
- da6e729f-f06e-4e60-8215-760ec6a93b90
- 042c1edd-ffbe-4a55-9c77-e89cf55df093
- 05f6cdc8-30ec-46fd-8249-26f571227906
- 2a682c92-a744-44f0-a7e8-850e8d5a654b
- 541d3eb4-36c1-43aa-bc89-447b48cb2502
- 08bbb8eb-07b7-49b6-9d82-074d858ed3a5
- 0eda134a-b741-4d93-b7d1-5bdf8220a6d4
- d37a128a-b488-4b99-93d7-7912b652adbe
- 0931f513-844e-4ab2-b66c-41a50a8bbc14
- 0f4c77d7-1037-4f7c-a7f0-ed3c514f4bfd
- 5e8ecf1c-504b-48a8-aa5f-bed984984657
- 7c64b6b8-91ae-44bb-b797-f8b6c6f60fc0
- 8fd65cdd-8384-479e-9d55-9a0c1a02cb21
- 0b0e8e04-773c-4243-96d7-e72b7def042c
- 0e32b0a7-4c0a-440f-95f7-1be074d07ffd
- 0b2ff954-8ed7-4da4-b8b2-548842eb4aa7
- 4eaa5ad8-8634-40db-9ba0-5c9e1e27b92c
- b243b2e2-8dff-45f8-b4cc-0a3e4213c133
- e3a5ee34-e8bc-4482-99e0-65c31f1b49c0
- e8625372-813f-4792-a3f6-1e8d6e54ecd2
- 0b5ef09d-fb54-401a-8a82-f566ee207c3e
- 20a33f1e-7d41-4216-9626-9509b2eb821a
- 0cca81fc-6221-40c9-9bb9-64f825cd5890
- 0d37e5fc-206d-4655-b224-286d36e1e28c
- 0d7c04c5-1f6e-4e57-af50-f8f10498fc0f
- 3c2f10e9-8065-4323-8747-ed73d963fc6e
- 0e5452d6-2099-4f4d-aef2-911e2cddbcd2
- 0fc144f6-8ca1-488c-9449-c4ccd2a291e6
- 3d555361-1552-4da1-be90-e303d86a35d4
- 44a9eb46-2cff-4979-a2a2-3c45d03ae25d
- 71eeafd2-9068-48cb-914b-1c01a9a7aa31
- b0dd4365-2e51-479b-bf92-0359fed6a5c2
- 102af1bb-7030-445b-b955-28eff65825ef
- 1253f0f7-3057-4e82-b6ea-c283a7326c6c
- 1256f922-cf92-4ad7-80d2-f64fef1d5126
- 1273f755-0620-4138-bddf-0359ff98b624
- a909be1a-db63-4901-8ab7-eaaf2374a733
- 132120cb-bc30-4b5e-bf80-50ce524e00b2
- 134b336a-facb-4160-a2dd-b005acae2d30
- 1355076a-40bb-491b-a041-7a0e4b2d9401
- 3c412ede-ebaa-4d81-8b92-5657c20f54e9
- 175b04ca-3c98-40c4-8071-9a4dfcd5ed71
- 17be4ae3-6d50-4a6e-a672-62e8b4fe342b
- 180a6f49-e6b6-4e67-aabb-34bf8df3ddaa
- 5daa3d1c-59e8-44b5-9492-1f669605082f
- 8497f42b-7ff0-4ffa-b4de-239a4804c9b5
- 9b65fda5-e280-4a1c-aea1-71315eefb70a
- b6bd00d0-afcc-41aa-928e-bc5309704f05
- e81aa5b3-ba48-4a4a-ad92-465c22f8afbe
- 189f3cee-920f-4b63-9bbd-b469b4a22aa5
- ea5a60c5-f7d6-4aad-9671-a5dc279ec813
- 19c33961-827e-4dbd-871b-bd5195ef85bc
- 19c51421-004f-4c5e-8120-77439abd287d
- 1a51831b-6f03-4488-b64b-6c57ff4d99f2
- 1e38fc84-1c2a-40a8-b4ee-638e9bb6be81
- 532fdce5-82b0-443d-a049-38f71442b870
- 1f3cb3fb-05e8-4c88-8730-225fce392330
- 22abe674-05a0-4b33-8e22-776db3ec400d
- 23a085e9-db89-4cbc-9155-040710bee639
- 268d23bb-a64c-4c9f-b20f-feb5561dd09e
- 571d68be-3c1c-435a-87bd-048e8b36ee91
- df0edb31-1a75-43a9-8bb2-c941cb2093c9
- ea8c96aa-50a7-4597-b616-d64d2a1fe6ba
- 290f4903-73a5-4bd6-a520-00a038a8e646
- 292f9385-c587-4801-a772-4528351dcb52
- 2986bcec-823e-498f-8dc0-8894a4669815
- 29a6f001-61f2-4700-8cfd-b48428dcd39e
- 2a8a610c-6b18-46b5-aa00-9539c636ad98
- 2ac8b10f-0c56-41d2-b8e4-7b43ee93c6a5
- 2b617196-9d56-469f-a8ab-f52ca46906f0
- 2c95d091-027f-4213-8419-62705c766dfd
- 2f42ba95-4631-4f2e-bb32-4bb7e22bf452
- 2f740ea3-0c60-4b51-8a35-ea5670d07487
- 34662e33-3e83-4ddf-9f6c-59355820f27a
- 3709a1e3-7eb7-4256-9dd6-08f11a6e090d
- 38761db9-f449-4b18-8983-848acd7b551a
- 38a4c3b9-d575-4dbb-b312-b27daa16aaf8
- 3910072a-5f34-4b89-8c5a-aa61552a0beb
- 3e6b0c15-13ed-46fc-bbbd-e50bb8419d87
- 433e84ef-5cda-4c35-b57c-fb43a64bd3d0
- 43854f32-8630-4e57-94ab-46c545174c17
- 47610c9d-d53d-4eda-b4d8-346c62ea71d2
- 4a3732e5-77c0-49ce-8d8d-28813bd7f3b4
- 4b3e9e1a-b1da-4d6d-8c17-d166b7114d79
- 4bfbdd52-31b4-4459-b4df-ce93d47f930c
- 4eb6b992-6a3c-4393-b125-1511b516cfc9
- 50bbe6b9-41e7-403f-a340-a905c9e142a0
- 525c3d90-6aec-4d99-a004-fefd9b82b3eb
- 545ecacf-68b5-4755-a5f0-b36c8ec83d05
- 552377a1-5446-49a1-986f-18057c08e215
- 55ddd9c9-64cd-4669-9cb2-3c9c5623997e
- 5a0bec90-0d9f-4b2a-9a99-02790f3b9e13
- 60391999-783f-4e05-8d30-d109b92ce8df
- 63061586-8fab-40cc-8130-4618c2dc359a
- 6b1dbd60-1997-4441-9324-fa6ce0393dd5
- 74f46ed5-5143-4c19-bcfa-30112d13b0e8
- 76583811-448a-4c3b-a632-daece083c84c
- 76dfc1d3-36cf-4814-9672-cf5ad560e7d9
- 7784b876-792e-4529-8d6c-e120b79b68d4
- 7815cecd-da0e-41c0-adf8-5456aabbc983
- 78cc5c8d-0280-4bd4-aaae-28b6e7621ac8
- 79647e46-f56c-4ab3-94ae-ced04814fc7b
- 798b125a-3662-40e8-a7dc-8c92c95b09bd
- 7b7aa633-5388-4cd4-bc22-9ce4129052cf
- 7cbd9073-f1f7-442f-a862-abb9abb99b93
- 7e093a5a-a180-45e4-a93f-ab850d8f7c5c
- 7eea1c46-ed31-4f3d-9f01-3548c74f8f54
- 822bc76b-e141-442a-ba98-e829861b9a2d
- 82960993-53cb-48a5-9551-f7829f17e130
- 85d9fa97-42ad-4dea-89ca-2ae79d16bc09
- 8671d01e-8295-42d1-a649-50d032b32db4
- 875a4fe4-cd32-4aa7-be33-2533be56d4df
- 8c683482-61b6-4e58-bcb1-239e01bb8cb6
- 8c86904a-432c-4dbe-b5df-8a9c4e366b8c
- 8dacd1f6-a1d7-4111-a6c5-f9900b5216a9
- 8dcc2cb7-3437-4f9a-909f-a642242eaf1a
- 8e7a9685-0ad9-42f5-aa9f-e148238083c5
- 915590f9-98dd-4386-bfa8-6991a08f267e
- 9473c0ab-b789-49f6-9603-d656bbb6d2dc
- 95208699-10b6-48a4-a8fb-17db30b5cb19
- 958b733f-d02c-4fd1-bc5c-a8b91518776c
- 98ca890d-6424-4bef-a618-f8edac470cdf
- 98d87933-a7b5-4b31-a08d-9328f5a80c1e
- 9a8a42cc-9a6e-4585-9dba-da124ed6fc0d
- 9af8d66a-1679-4cc7-96c4-8716a38a332e
- 9d3e8ba8-9c30-4afb-a1df-18f47309f3b5
- 9fd09e97-4a04-4e2e-9b01-36d40ce52963
- a023441b-af8b-4dca-a697-0cca84adffaa
- a370ae6d-fed0-4dee-8d2a-cbe4b746b47c
- a59aef3e-d290-48f7-a063-7331dad69d03
- a6024748-56c7-4eb4-a34d-2fafc1b5f876
- a60263a2-fd37-4d86-bc60-bbb24d4c9549
- a689d186-029b-444d-a7f0-61b1f428e842
- a77fc93a-6d85-491b-8357-90dfe117eae5
- a9571148-38ef-4be5-8772-ed0922217310
- a99bb11e-f59f-4624-9d42-f3822574a932
- ac856d48-3eba-4d54-a0cd-a6df891b5262
- ad28f5af-51e2-4d7a-8ac0-d262da8783e8
- b08c55a9-3130-4693-b95b-180bfa0afca9
- bae8e681-c77f-49b4-974a-eba4ab92a4fd
- bcb549d5-214b-4e83-99c4-3a52669b8220
- bf8f0514-3e51-4d5a-8ecd-eee873c67cab
- bfcd4305-fcb2-4c0e-b839-bed56d9ee520
- c0538a56-5aa5-47ee-b876-e06b398f4776
- c0c1d755-28eb-455d-85f9-f03694deb96b
- c0dbbd52-a1aa-4eb1-9c2d-090b3329f1d8
- c1c41e59-dc5c-47f2-8a87-2a8aefbd16d4
- c7cf9a1d-e16b-4022-b764-a6c9c43a886f
- c94b0f9b-2cb6-47a3-8cae-90c9b2f7b22f
- ca4d0361-e124-4c59-96ce-0041f205f913
- cc422dcf-9cdf-4f49-afc2-95ff881c021d
- cdc67be7-884e-4ec7-bcd0-5e92ef6294bb
- d241153f-70c7-4dd0-b77a-640153d7e477
- d50372c5-edcb-4fe5-9abd-99b226088cfd
- d5fdfa66-88c2-4573-b647-89bb9c602fec
- d66014db-d7ff-4ecc-bc21-d7574ec13599
- d84f3551-6aeb-4083-9d6d-6066df4f5813
- d8ffb31c-6239-4ae7-8cf3-4951c8657745
- d9bf5a6a-6639-4d1b-a56f-d6dfca1186d8
- dd8c4d9a-82a6-4062-b72a-3b3786f67b0e
- de4398a3-06c4-4818-9aa1-dcdfb6c025ab
- e0a46aa8-8368-4de8-9079-d0cce703a4f7
- e193c273-ead6-4db5-95a0-b33b4258ea4b
- e24dc281-5016-4e32-8dd3-1c5e367d2ef4
- e2cb8438-9172-4392-9353-033cb8e47a13
- e3e8897d-7fa2-4a02-bafe-952023c7ca33
- e5e66e3f-b1f9-4f4e-9d37-cd630112b323
- eb21f18b-742f-4944-9e51-e7cdf2346953
- ed78a372-bfcd-4cd2-9a58-c6dc14cdaafc
- f52a34e2-903d-441c-9a76-6c682fc7f79d
- f7729c89-4e21-4b70-9a1c-274f439a720e
- f9011f5a-a3b5-4a7b-a1ef-1ece34c9b45b
- f9ac4f78-6391-417e-b30e-2e8333b67eca
- fc314ebb-7e44-44c9-a17a-003878583700
- fcfe1c50-142d-4325-8214-3c9a9824d05e
- fd400658-6e9c-4f3d-b5fd-4fb048baec3e
- fd8fe69b-7da4-4809-8bec-5381ff10f40a
- 169c8f12-ff75-4d43-a933-0de68e521d49
- 2b2ef018-b872-43ea-8df3-0d5b789a1562
- 3c1db061-63f0-4f9a-b712-01b467355fdd
- 41dab8a6-56a1-4a50-8685-18f08a775f52
- 71a60f77-9b7b-4457-9239-2e3a8554dfd8
- 831e95a5-85ea-4336-82ed-b7e529aefa02

## Risk + rollback
Low risk: this is a record only — nothing is applied by the dreamer. Rollback = dismiss the proposal (cli/proposals.sh dismiss). A later human-applied change carries its own risk assessment.

## Files touched
- (decided at apply time by a human)

---
_Proposed by the memory dreaming loop (propose-only, TODO 4). The dreamer NEVER applies proposals — review with `cli/proposals.sh`; applying is a human decision._

## Review (2026-12-13) — findings complete; policy changes remain propose-only

Analysis ran against the LIVE corpus (224 chuck facts pulled via
`interface.list_memories`) with the CURRENT repo detector code
(`memory/dreaming.py` + `memory/policy.py`, host-side).

### 1. This proposal's evidence base was mostly a detector artifact — fixed + deployed

- The 2026-12-12 10:00 dream pass emitted **2,038 duplication findings**
  (2,033 harness_implication) over just 200 unique facts (~20 findings/fact).
- Root cause: the PRE-FIX detector. The explicit-supersede-wording arm of
  `policy.is_supersede` (`supersed\w*` matches the WORD alone, no object
  requirement) fired unbounded, and stem-similarity was hardcoded 1.0 —
  one kb_medical fact containing "supersedes prior..." paired with EVERY
  corpus fact.
- The fix (TODO 1 tuning) landed in `4065937` (2026-12-12): Jaccard floor
  (`stem_similarity_floor`=0.5) gating both policy-match arms, MEASURED
  similarity, per-stem cluster cap (5), 200-finding ceiling. Deployed with
  the 2026-12-13 skill-runner rebuild.
- **Re-run with current code: 48 pairs** (signals: snapshot_restatement 27,
  supersede_stem 16, token_overlap 5), every one hand-checked as a GENUINE
  duplicate. The next dream pass reports reality.

### 2. The real ongoing gap: write-time dedupe source coverage

- The write-time guard applies ONLY to `source="harness_reflection"` +
  `infer=False` deterministic writes (`interface.py` dedupe gate — by
  design; docstring: "Other sources ... and infer=True extractions are
  untouched").
- `recent_activity` (scheduler, daily 17:00 CT) writes LLM-extracted facts
  with `source="scheduled"` — every run re-summarizes the lookback window
  and regenerates wording variants of the same events. mem0's own LLM
  dedupe does not consolidate them (self-contained dated sentences).
- Evidence: 43/48 pairs involve `scheduled`/`pi_chat` facts dated
  2026-12-05→12-12 — POST-guard, i.e. accumulating right now. Clusters:
  STATIC SAINTS x5, reflection-count x5, kb_medical x5, kanban
  discard_idea x5, extract_frame x4, creative_spend x4, kb_ingest x4,
  office-admin x4, scheduler-guard x3, roadtrip x2, retirement-PDF x2
  (cross-source pi_chat vs scheduled), media_generate_shot x2, charter x2,
  publish_file x2.
- The November `harness_reflection` clusters (reflection-count, kb_medical,
  2026-11-08/15) PREDATE the write-time guard — historical, not guard
  failures. The guard would catch same-stem restatements today.

### 3. Residual write-time risk: wording arm has no topicality gate

- `is_supersede`'s `supersed\w*` arm returns True for ANY candidate when
  the new text contains the word — at write time a supersede-worded fact
  could refresh its top hit (cosine above floor, e.g. 0.3) even when
  topically unrelated. The DETECTOR now gates on Jaccard >= 0.5; the
  WRITE-TIME path does not. Blast radius is currently small
  (harness_reflection-only + semantic query surfaces nearest facts), but
  it widens if source coverage is extended (recommendation 4b).

### Recommendations (decisions — chuck)

- **4a. Backlog cleanup (26 deletes / 23 keeps, appendix below).** Options:
  (i) exercise the digest vetoes (`cli/memory-admin.sh delete <id>` —
  tombstoned, tier-logged); (ii) enable `MEMORY_DREAMER_MERGE_HARNESS=true`
  for bounded auto-merge runs (keep-newer, tombstone + `supersedes_id`
  link — cleaner provenance; needs env + recreate); (iii) the reviewed
  list below as ready-to-run commands. Recommendation: (iii)/(i) — no
  infra change, per-fact control. The kb_medical family (5 linked +
  `45e08238` unlinked by the Jaccard floor) needs chuck's pick of which
  wording is canonical.
- **4b. Structural fix for the accumulation** — NEW proposal: stop
  `recent_activity` regenerating the same events daily (skill-side
  update-in-place of its own prior activity fact, or a post-extraction
  restatement check for `source="scheduled"` writes). Lean: skill-side —
  the skill owns the activity-fact concept and should own its lifecycle.
- **4c. Wording-arm hardening** — NEW proposal (small): require a
  topicality floor (Jaccard >= stem floor, mirroring the detector) in the
  write-time `is_supersede` wording arm; matters more if 4b widens source
  coverage. Tests: extend the policy suite.
- **4d. This proposal's disposition:** premise resolved (detector fixed;
  November pairs historical) — recommend DISMISS as review-complete once
  4b/4c are spun out as their own proposals (clean lifecycle), or keep
  open as the umbrella. Chuck's call.

### Appendix — cleanup candidates (2026-12-13, current-code detection)

Keep = newest per cluster (created_at, then text length). DELETE = the
stale twin. Full list in the review session output; machine-readable copy
was held in /tmp (ephemeral) — regenerate with the re-run script noted in
the review if needed. Notable deletes (id prefix, source, date -> keeper):

- 541d3eb4, 05f6cdc8 (scheduled) -> 5ded2237 (scheduler-guard cluster)
- 0931f513, 0f4c77d7, 5e8ecf1c (scheduled) -> 42f756aa (kanban cluster)
- 3d555361, 0fc144f6 (scheduled) -> b0dd4365 (extract_frame cluster)
- 180a6f49, 5daa3d1c (scheduled) -> 7815cecd (STATIC SAINTS cluster)
- df0edb31, 268d23bb (scheduled) -> 571d68be (creative_spend cluster)
- 2966728d, 2f42ba95 (harness_reflection) -> 552377a1; d71e9d5b ->
  cc422dcf (kb_medical family — chuck picks canonical; 45e08238 unlinked)
- 4b14f019, b3030d8c (harness_reflection) -> a8500869; bda15e71 ->
  ebd20df4 (reflection-count cluster)
- 2ea74cd9 (pi_chat) -> 02c6413d; a60263a2 -> ac856d48 (kb_ingest cluster)
- 08bbb8eb -> d37a128a (charter); 0cca81fc -> 0a438198; 0e32b0a7 ->
  0b0e8e04 (office-admin); 0d7c04c5 -> 3c2f10e9 (roadtrip)
- 1e38fc84 -> 532fdce5 (media_generate_shot); 9829dcae -> 4ec5c31a
  (retirement PDFs, cross-source); 76583811 -> 6b1dbd60 (publish_file)

### Addendum — cleanup executed (2026-12-13, accepted by chuck)

- **Wave 1**: 26 deletes (appendix above) via `cli/memory-admin.sh delete`
  (tombstoned + tier-logged). 224 → 198 facts.
- **Wave 2**: 7 more deletes surfaced after wave 1 — the per-stem cap (5)
  had hidden them; uncapped component analysis on the post-wave-1 corpus:
  - kanban discard_idea: 8fd65cdd, 7c64b6b8 → keep 42f756aa (12-12)
  - media interface (pre-dated): 4eaa5ad8 → keep e3a5ee34 (11-03)
  - kb_medical: 552377a1 → keep cc422dcf (288 chars, longest)
  - creative_spend: ea8c96aa → keep 571d68be (12-09)
  - STATIC SAINTS: e81aa5b3 → keep 8497f42b (12-10)
  - reflection-count: a8500869 → keep ebd20df4 (11-15)
  198 → 191 facts.
- **Final state**: 191 chuck facts, current-detector flagged pairs = **0**
  (was 2,038 findings pre-fix / 48 genuine pairs pre-cleanup).
- Known unflagged residue (below detector floors, left in place):
  45e08238 (kb_medical "designated" wording — carries unique rationale),
  bcb549d5 (kanban 12-11 variant — Jaccard under all three signal floors).
- Disposition: DISMISSED (review-complete). Follow-ups spun out:
  `tier2-recent-activity-fact-lifecycle-chuck-20261213` (4b) and
  `tier2-dedupe-wording-arm-floor-chuck-20261213` (4c).
