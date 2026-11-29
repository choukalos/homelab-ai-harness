# Scene construction (S6, S7)

Building individual scenes that earn their existence. The scene spec
(format: `../scene-spec.md`) is the contract; this is the craft behind
filling it well.

## Process

1. **Enter late, leave early.** Start the scene after the boring
   arrival; end it at the moment of change, not after the characters
   process it. The processing belongs to the *next* scene (or the
   sequel — pacing-tension.md).
2. **Give the POV character a goal for the scene** (the `objective`).
   A scene where the protagonist is passive is a scene where the plot
   happens *to* them — find the want, or cut the scene.
3. **Escalate within the scene:** goal → obstacle → raised obstacle →
   turning point. Two beats of escalation minimum; one is a vignette.
4. **Choose the value shift.** Every scene flips a value: hope→dread,
   trust→betrayal, freedom→captivity. The `emotional_start` →
   `emotional_end` fields are the value shift, stated.
5. **Decide what the audience knows vs what the character knows**
   (information asymmetry): dramatic irony (audience knows more),
   suspense (character knows more), mystery (both know less). The
   canon ledger's `revealed_to` fields are where this is enforced.
6. **End on the turn or the new question** — never on a summary of what
   just happened.

## Principles

- **One scene, one primary change.** Multiple simultaneous turns muddle
  the value shift; split the scene.
- **Conflict is the engine, not the event.** Two characters who want the
  same thing, or one character torn between two wants, generate conflict
  without a single raised voice.
- **Subtext over text:** the scene's real content is what the characters
   don't say (dialogue-subtext.md). The event is the surface; the shift
  is the scene.
- **Sensory specificity is the difference between description and
  scene.** One precise detail (the hand log's cracked spine) beats three
  generic adjectives.
- **The scene must be dramatized, not narrated:** show the decision
  being made under pressure, not a report that a decision was made.

## Failure modes

- **The conversation scene** — two characters exchange information they
  already had. Information the reader already has is not dialogue; it's
  a recap.
- **The scene that explains** — a scene whose only purpose is exposition
  is a paragraph wearing a scene's clothes. Exposition must be paid for
  with conflict or character.
- **No turn** — the scene ends where it started (the validator catches
  the empty `outcome`; the critic catches the fake one).
- **Staging amnesia** — characters who just met in the previous scene
  behave like strangers. Check `continuity.character_state`.
- **The montage trap** — a "scene" that's a series of images without a
  goal or turn. Montages belong in the outline, not the scene list.

## Self-check (per scene spec)

- [ ] POV character has a goal the scene resists
- [ ] At least two beats of escalation
- [ ] Value shift stated (emotional_start → emotional_end)
- [ ] Information asymmetry chosen deliberately
- [ ] Ends on the turn / new question
- [ ] `required_elements` are things the scene *needs*, not a wish list
- [ ] A reader could predict the turn from the setup (earned) but not
      its exact form (surprising)
