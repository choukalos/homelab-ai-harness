# Scene spec format

Every scene is a machine-checkable spec **before** any prose exists. The
spec forces the writing model to understand what the scene is doing. It
is not a rigid formula — it is a contract.

## File: `scenes/<id>.json`

```json
{
  "id": "CH01-SC03",
  "title": "The Discovery",
  "pov": "aria",
  "purpose": {
    "plot": "Reveal that the signal responds to questions",
    "character": "Establish Aria's curiosity outrunning her caution",
    "theme": "Introduce the cost of knowledge"
  },
  "emotional_start": "curiosity",
  "emotional_end": "dread",
  "objective": "Discover the signal's origin",
  "conflict": "The signal responds to her questions — and answers in her father's phrasing",
  "turning_point": "It uses her childhood nickname",
  "outcome": "Aria realizes the signal knows her personally",
  "required_elements": ["foreshadowing", "sensory_atmosphere", "character_decision"],
  "assumed_knowledge": {
    "aria": ["f001"]
  },
  "continuity": {
    "location": "research_station",
    "timeline": "day_1",
    "characters": ["aria", "signal"],
    "character_state": "Aria alone on deck 4, off-shift, hand log open"
  },
  "parallel": false
}
```

## Field rules (validator-enforced)

- **`id`**: `CH<NN>-SC<NN>` (zero-padded, e.g. `CH01-SC03`). Unique across
  the project. Serialized work: `S01E03-SC02`.
- **`pov`**: a character id (or `"audience"` for omniscient/external
  scenes). Must exist in the bible.
- **`purpose`**: all three of `plot` / `character` / `theme` required.
  A scene that only advances plot is a warning (flat); a scene with no
  plot purpose is fine (character scenes earn their place via
  character + theme).
- **`emotional_start` / `emotional_end`**: the scene's emotional
  trajectory. Same start and end with no `turning_point` → the scene
  changes nothing → error (see the rule below).
- **`objective`**: what the POV character wants in this scene.
- **`conflict`**: what prevents them (external, interpersonal, or
  internal).
- **`turning_point`**: the moment the scene's situation changes.
- **`outcome`**: what is different after the scene (knowledge, want,
  belief, fear, capability, or situation).
- **`required_elements`**: free list — things this scene must contain
  (`foreshadowing`, `sensory_atmosphere`, `character_decision`,
  `reveal`, `callback`, ...). The drafting prompt includes them; the
  critique checks them.
- **`assumed_knowledge`**: `{character_id: [canon_fact_ids]}` — the facts
  the scene **relies on** that character knowing. Validator: every fact
  id must exist in canon AND the character must be in the fact's
  `revealed_to`. This is the knowledge-leak check — the machine version
  of "the antagonist must not know the chapter-3 secret."
- **`continuity.location`**: a location id from the bible.
- **`continuity.timeline`**: a time label; exact duplicates across
  scenes → warning unless `parallel: true`.
- **`continuity.characters`**: every character present (ids). Each must
  exist in the bible.
- **`continuity.character_state`**: free text — where/what-state each
  present character is at scene start (the draft must match this).

## `scenes/index.json`

```json
{
  "order": ["CH01-SC01", "CH01-SC02", "CH01-SC03", "CH01-SC04"],
  "chapters": [
    {"id": "CH01", "title": "The Signal", "scenes": ["CH01-SC01", "CH01-SC02", "CH01-SC03", "CH01-SC04"]}
  ]
}
```

- Every id in `order` must have a file; every file must be in `order`.
- Chapters group scenes for the drafting stage (S7 drafts per chapter).

## The rule: every scene changes something

A scene must change at least one of: what a character **knows**,
**wants**, **feels**, **believes**, **fears**, or is **capable of doing**
— or the situation itself. Machine proxy: `outcome` non-empty AND
(`emotional_start` ≠ `emotional_end` OR `turning_point` non-empty).
If a scene can't fill `outcome`, it doesn't exist yet — merge it, cut it,
or find its turn.

## The drafting contract (S7)

The draft prompt for a chapter includes, per scene: the full spec, the
relevant canon facts (only those each present character may know —
`revealed_to` filtering), the character voice notes, and the
`required_elements`. The draft must:

- match `continuity.character_state` at the scene's start,
- land the `turning_point` and `outcome`,
- move the emotion from `emotional_start` to `emotional_end`,
- contain every `required_elements` item,
- never let a character act on a fact outside their knowledge.

The critique (S8) checks the draft against the spec — the spec is the
contract the prose must honor.
