# Story bible format

The bible is the **source of truth** for everything established in the
story. It lives in `<project>/story-bible/`. It is structured JSON (+
markdown for the world) so `validate_story.py` can check it
deterministically. The LLM writes it; the validator polices it.

## Layout

```
story-bible/
├── canon.json            # established facts (the knowledge ledger)
├── characters/
│   └── <char_id>.json    # one file per character
├── locations.json
├── relationships.json
├── timeline.json
├── threads.json
└── world.md              # prose world description (lore, rules, history)
```

## canon.json — the knowledge ledger

The single most important file. Every established fact is a record:

```json
[
  {
    "id": "f001",
    "fact": "The signal uses Aria's childhood nickname",
    "revealed_to": ["aria", "audience"],
    "revealed_in": "CH01-SC03"
  },
  {
    "id": "f002",
    "fact": "Commander Voss has been in contact with the signal",
    "revealed_to": ["voss"],
    "revealed_in": null
  }
]
```

- `revealed_to`: which characters **know** this fact. Use `"audience"` for
  facts the reader knows but no character does (dramatic irony). A fact
  revealed to no one is a warning (it may be a draft artifact).
- `revealed_in`: the scene id where the fact becomes known to those
  characters, or `null` if known from the start.
- **The rule:** a character may only act on a fact if they are in its
  `revealed_to`. The validator enforces this via scenes'
  `assumed_knowledge` (see scene-spec.md). This is what keeps the
  antagonist from knowing the chapter-3 secret in chapter 5.

## characters/<char_id>.json

```json
{
  "id": "aria",
  "name": "Aria Chen",
  "role": "protagonist",
  "wants": "to prove the signal is a message, not a threat",
  "needs": "to accept she cannot control what she discovers",
  "fears": "being the last person who knows something real",
  "wound": "her father's abandoned research, dismissed by the institute",
  "secret": "she detected the signal three weeks before the official alert",
  "arc": {
    "start": "rational, in control, certain of the science",
    "end": "humbled, open to the unknown, still fighting"
  },
  "voice": "precise, dry humor under stress, short sentences when afraid",
  "knowledge": ["f001"],
  "state": {
    "location": "research_station",
    "injuries": [],
    "possessions": ["hand_log", "fathers_notebook"],
    "relationships_note": "trusts no one on the station except Miro"
  }
}
```

- `knowledge`: **cumulative** — every canon fact id this character knows
  at the *current* story position. Updated as the story progresses (S10
  maintenance). Must be a subset of canon ids.
- `wants`/`needs`/`fears`/`wound`/`secret`: the psychology core (see
  `craft/character-arc.md`). Want = external goal; need = internal truth;
  the arc is the collision.
- `state`: current situational state (location, injuries, possessions).
  Checked by the validator for location referential integrity.

## locations.json

```json
[
  {"id": "research_station", "name": "Kessler Research Station",
   "description": "Orbital platform, 6 decks, cold industrial, one greenhouse",
   "rules": "airlock protocol; comms lag 40 min to Earth"}
]
```

Every scene's `continuity.location` must be one of these ids.

## relationships.json

```json
[
  {"from": "aria", "to": "voss", "type": "antagonistic",
   "tension": "Voss wants the signal contained; Aria wants it understood",
   "history": "Voss dismissed Aria's father's work"}
]
```

`from`/`to` must be character ids. The validator checks referential
integrity; the critic checks whether the relationships drive the plot.

## timeline.json

```json
[
  {"id": "e001", "event": "Aria detects the anomaly", "scene_id": "CH01-SC01",
   "time": "day_1", "participants": ["aria"]},
  {"id": "e002", "event": "The signal responds", "scene_id": "CH01-SC03",
   "time": "day_1", "participants": ["aria"]}
]
```

- `scene_id` must exist in `scenes/index.json` (or `null` for backstory).
- `time`: a free-form label (`day_1`, `act_2_week_3`). Exact duplicates
  across scenes are a **warning** (parallel scenes are legitimate — mark
  them `parallel: true` in the scene spec to silence it).

## threads.json — open promises

Every unresolved mystery, promise to the reader, or planted foreshadowing:

```json
[
  {"id": "t001", "thread": "Why does the signal know Aria's nickname?",
   "opened": "CH01-SC03", "status": "open", "payoff": null},
  {"id": "t002", "thread": "Miro's missing log entries",
   "opened": "CH01-SC05", "status": "closed", "payoff": "CH02-SC01"}
]
```

- `status: closed` **requires** a `payoff` scene id that exists and comes
  after `opened` (validator-enforced).
- An open thread with no planned payoff scene is a warning — every thread
  must be *intended* to resolve (or be explicitly marked `status:
  "deferred"` for serialized work).

## world.md

Prose: setting, rules (what is and isn't possible), history, factions,
culture. The structured files above are the machine-checkable skeleton;
`world.md` is the depth. Keep world **rules** explicit and few — rules are
what continuity is checked against.

## Maintenance (S10)

After each chapter draft + critique:

1. New facts established → add to `canon.json` with `revealed_to` +
   `revealed_in`.
2. Characters who learned something → add the fact id to their
   `knowledge`.
3. New/changed relationships → `relationships.json`.
4. Events → `timeline.json`.
5. Threads opened/closed → `threads.json` (closing requires the payoff).
6. Run `validate_story.py all`.

The bible is **append-mostly**: established facts are never deleted, only
superseded (mark `"superseded_by": "<id>"` — the validator flags
superseded facts still cited by a scene's `assumed_knowledge`).
