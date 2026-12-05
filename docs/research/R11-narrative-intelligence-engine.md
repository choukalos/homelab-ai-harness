> Source: ChatGPT conversation export (insight doc), 2026-11-29 — raw transcript, unedited.
> Consumed by `docs/creative-studio/smoke-run-plan.md` (Creative Studio plan — retired from repo root 2026-12-05) and the
> R10 gap analysis. Renamed from `chatgpt_insights_story_narrative_process.md`
> for the docs/research/ home (plan §8 housekeeping).

What you're missing is a Narrative Intelligence Engine — not just another collection of creative tools.
You already have capabilities for film, music, visual art, and comics. Those are essentially medium-specific production pipelines. What you need is an intelligence layer that can conceive, develop, structure, write, critique, and evolve stories before handing them off to those production pipelines.
I'd build this as a dedicated Storytelling & Narrative Studio in your homelab.
The important distinction is this:
A film tool knows how to make a film.
A song tool knows how to make a song.
An image tool knows how to create an image.
A narrative engine knows how to make someone care about what happens next.
That last capability is a much deeper problem.
I'd approach it as a combination of creative agents, specialized MCP servers, reusable skills, a narrative knowledge base, and a rigorous iterative writing process.
1. The architecture I'd build
Narrative Intelligence Engine
Creative direction · Story conception · Narrative reasoning
Story Architect
Premise, structure, plot
World Builder
Worlds, lore, consistency
Character Engine
Psychology, arcs, relationships
Narrative Writer
Scenes, prose, dialogue
Story Doctor
Critique, pacing, tension
Continuity Editor
Canon, logic, timelines
Narrative Knowledge & Memory
Story bible · Character database · World lore · Events · Canon · Research
Film
Music
Art & Images
Comics
Games
Books
I would make the narrative engine independent of your other creative systems. They should consume its outputs, but they should also be able to send feedback to it.
For example, your film pipeline might report that a scene is too expensive to produce. The narrative engine could propose a different scene that preserves the emotional impact.
That's the sort of cross-disciplinary intelligence you want.
2. The specialist agents you should build
I would build eight specialist roles. They don't all need separate LLM instances; they need separate responsibilities, instructions, and evaluation criteria.
Comment organiser un roman complexe : timeline, personnages et intrigues

 
1. The Story Architect
Highest priority
Generates original premises and story concepts.
Finds the central dramatic question.
Designs three-act, five-act, nonlinear, episodic, or experimental structures.
Creates plot twists, reveals, reversals, and endings.
Understands setup, payoff, escalation, and dramatic irony.
Output: Story concept, logline, synopsis, beat sheet, outline.
The Evolution of a Fantasy Map | Go Teen Writers

 
2. The World Builder
Creates believable fictional worlds.
Develops cultures, politics, religions, economies, geography, and history.
Establishes world rules and limitations.
Creates factions, institutions, legends, and conflicts.
Ensures the world generates story opportunities.
Output: World bible, lore, history, maps, rules, factions.
Emotional Framing ~2. The Most Known Frames | by Mecnun ALYEL | Mr. Plan ₿ Publication | Medium

 
3. The Character Psychologist
Creates psychologically credible characters.
Defines wants, needs, fears, wounds, contradictions, and secrets.
Develops relationships and interpersonal conflict.
Creates character arcs.
Ensures characters make decisions consistent with their psychology.
Output: Character bible, relationship maps, arc trajectories.
Westbrae Literary Group

 
4. The Narrative Writer
Writes compelling prose and scenes.
Creates natural dialogue and distinctive voices.
Controls rhythm, pacing, tension, and atmosphere.
Uses subtext rather than explaining everything.
Balances exposition, action, and emotion.
Output: Chapters, scenes, dialogue, narration, scripts.
Polish – Script Doctor | FinalBit AI Agent

 
5. The Story Doctor
Finds boring sections and weak plot points.
Identifies plot holes and contrivances.
Evaluates pacing and emotional impact.
Challenges predictable choices.
Proposes alternative story directions.
Output: Editorial reports, revision plans, alternative beats.
Fasciculus Temporum Illuminated Manuscript by Werner Rolevinck

 
6. The Continuity Editor
Tracks timelines and chronological events.
Checks character knowledge and whereabouts.
Maintains established canon.
Finds contradictions across chapters and episodes.
Tracks unresolved mysteries and promises.
Output: Continuity reports, event timelines, canon updates.
Storyboard That Alternative | AI Storyboard Generator | LlamaGen.AI

 
7. The Narrative Director
Determines what the audience should feel.
Controls reveals, suspense, surprise, and anticipation.
Manages point of view and information asymmetry.
Ensures each scene changes the situation.
Maintains the overall thematic vision.
Output: Emotional journey, scene objectives, narrative direction.
3 Simple Steps to Writing Strong Opening Sentences | by Writer's Dream | The Shortform | Medium

 
8. The Literary Editor
Improves sentence quality and prose.
Removes clichés and unnecessary exposition.
Improves imagery, metaphor, and rhythm.
Protects the author's distinctive voice.
Performs developmental and line editing.
Output: Polished prose, editorial recommendations, final manuscript.
One important design decision: Don't let the Writer also be its own final judge. A model that has just written something is often too attached to its own choices. Use a separate critic, preferably with a different model or at least a different evaluation prompt.
3. MCP servers I would build
This is where I'd spend a lot of your homelab engineering effort.
I wouldn't build 30 different MCP servers. I'd build six well-designed domain servers with clear tool boundaries.
A. Story Development MCP
Build first
This is the central creative workspace.
Tool
Purpose
generate_premises
Generate original story concepts
evaluate_premise
Score originality and potential
develop_logline
Create compelling loglines
build_story_outline
Generate story structures
generate_story_beats
Create detailed beat sheets
design_plot_twists
Develop unexpected but earned twists
design_subplots
Develop parallel storylines
analyze_story_structure
Find structural weaknesses
generate_alternatives
Explore different narrative directions
B. Worldbuilding MCP
This is the persistent fictional universe management system.
Tool
Purpose
create_world
Establish a fictional world
create_location
Build locations
create_faction
Create organizations and factions
create_culture
Develop cultural systems
create_world_rules
Define rules and constraints
create_history
Build historical events
query_world_lore
Retrieve relevant lore
check_world_consistency
Detect conflicting facts
C. Character Intelligence MCP
This should go considerably deeper than character descriptions.
Tool
Purpose
create_character
Build a character
develop_psychology
Define internal psychology
create_character_arc
Plan transformation
create_relationship
Build relationship dynamics
simulate_character_decision
Test believable decisions
generate_character_voice
Establish dialogue patterns
analyze_character_consistency
Find out-of-character behavior
D. Narrative Production MCP
This handles actual writing.
Tool
Purpose
write_scene
Generate a complete scene
write_chapter
Generate a chapter
write_dialogue
Create dialogue
rewrite_scene
Rewrite for a particular goal
change_point_of_view
Transform narrative perspective
expand_scene
Expand a scene
compress_scene
Tighten prose
write_alternative_ending
Explore alternative conclusions
E. Criticism & Quality MCP
This is arguably one of the most important components.
Tool
Purpose
critique_story
Overall narrative critique
analyze_pacing
Detect slow or rushed sections
analyze_tension
Measure dramatic escalation
analyze_emotional_impact
Evaluate emotional effectiveness
detect_plot_holes
Find logical inconsistencies
detect_cliches
Identify predictable storytelling
analyze_dialogue
Assess character voice
recommend_revisions
Generate actionable improvements
F. Story Memory & Canon MCP
This makes your system capable of producing long-form narratives without forgetting what happened.
Tool
Purpose
save_canon_fact
Record an established fact
retrieve_story_context
Retrieve relevant story memory
get_character_state
Retrieve current character state
get_event_timeline
Retrieve chronological events
get_unresolved_threads
Find open storylines
record_story_event
Record an event
check_continuity
Validate new content against canon
create_story_snapshot
Version the story state
A critical MCP design principle
Don't confuse MCP with your orchestration engine.
MCP provides standardized access to tools, resources, and reusable prompts. Your orchestration layer should determine which agent runs, in what order, with what context, and whether an output needs approval.
The official MCP architecture explicitly separates hosts, clients, and servers, and supports tools, resources, and prompts as distinct capabilities. 

GitHub
+2
4. The skills library you need
This is different from the MCP tools.
Tools perform operations. Skills teach the LLM how to perform creative work well.
I'd build a library of approximately 25–35 skills, organized into these categories.
Narrative craft skills
Skill
What it teaches
story-ideation
Original premise generation
logline-mastery
Compelling story hooks
dramatic-structure
Narrative structure
scene-construction
Building effective scenes
conflict-design
Internal and external conflict
suspense-and-tension
Creating anticipation
plot-twist-design
Meaningful reversals
subplot-weaving
Interconnecting narratives
thematic-storytelling
Embedding deeper meaning
ending-design
Satisfying conclusions
Character and emotion skills
psychological-character-design
character-transformation
character-relationships
character-voice
emotional-storytelling
dialogue-and-subtext
Literary writing skills
show-dont-tell
sensory-writing
metaphor-and-symbolism
narrative-pov
literary-prose
pacing-and-rhythm
dialogue-craft
Advanced narrative skills
These are where I'd put some real effort.
unreliable-narrator
nonlinear-storytelling
mystery-and-revelation
foreshadowing-and-payoff
dramatic-irony
multiple-perspective-narratives
long-form-narrative-continuity
episodic-storytelling
narrative-experimentation
Each skill should contain:
Purpose and intended outcome.
When to use it.
A clear process for applying it.
The underlying narrative principles.
Good and bad examples.
Common failure modes.
A self-evaluation checklist.
Suggested MCP tools to invoke.
My recommendation: Make skills process-oriented, not merely collections of writing advice. For example, plot-twist-design should teach the model to establish expectations, seed clues, create a plausible alternative interpretation, execute the reveal, and evaluate whether the reveal feels earned.
That is much more useful than telling an LLM to "write a surprising twist."
5. The most important part: your narrative production process
This is where I think you can get the biggest improvement.
Don't give the LLM a prompt like:
"Write me a compelling science fiction story about humanity discovering an alien civilization."
That is how you get generic AI fiction.
Instead, build a staged creative-development pipeline. Every stage has an artifact, a responsible agent, and a quality gate.
The end-to-end storytelling workflow
Creative exploration
Generate 10–20 different story concepts. Explore unusual combinations, conflicts, settings, themes, and premises.
Artifact: Concept portfolio
Concept selection
Critique concepts for originality, emotional potential, depth, commercial appeal (if relevant), and narrative sustainability.
Artifact: Selected concept and creative brief
Narrative architecture
Develop the central dramatic question, theme, premise, protagonist, antagonist, stakes, and intended audience experience.
Artifact: Story blueprint
World and character development
Build the world bible, character bibles, relationship dynamics, motivations, and histories.
Artifact: World and character bibles
Plot engineering
Develop the beginning, middle, end, major reversals, subplots, foreshadowing, mysteries, and payoff.
Artifact: Master plot outline
Scene architecture
Break the plot into scenes. Every scene needs a goal, conflict, turning point, and consequence.
Artifact: Scene-by-scene outline
Drafting
Write individual scenes and chapters using the approved narrative direction, voice, and canon.
Artifact: First manuscript
Independent critique
Send the manuscript to separate critics. Look for weak characterization, predictable plotting, poor pacing, and emotional flatness.
Artifact: Editorial report
Revision
Revise based on prioritized feedback. Preserve strong material and avoid changing things just to make changes.
Artifact: Revised manuscript
Continuity and quality assurance
Check all established facts, character knowledge, timelines, unresolved threads, and narrative promises.
Artifact: Validated manuscript and updated canon
Creative production handoff
Generate the film treatment, screenplay, comic script, illustrations, soundtrack brief, or other medium-specific materials.
Artifact: Production package
Make every scene earn its existence
I would build a standard scene specification that every writing agent must follow.
For example:

yaml
scene:
  id: CH01_SC03
  title: The Discovery
  pov: protagonist

  purpose:
    plot: Reveal the anomaly
    character: Establish protagonist's curiosity
    theme: Introduce the cost of knowledge

  emotional_start: Curiosity
  emotional_end: Dread

  objective: Discover the signal's origin
  conflict: The signal responds to her questions
  turning_point: It uses her childhood nickname
  outcome: She realizes it knows her

  required_elements:
    - Foreshadowing
    - Sensory atmosphere
    - Character decision
    - New information

  continuity:
    location: Research station
    timeline: Day 1
    character_state: Unaware of the signal's origin
This is not a rigid formula for every scene. It's a way of forcing the writing agent to understand what the scene is doing before generating prose.
A useful rule:
Every scene should change something.
It should change what a character knows, wants, feels, believes, fears, or is capable of doing.
6. Build a real narrative memory system
This is probably the second-biggest engineering investment after the writing process.
Long-form fiction is particularly challenging for local LLMs because they can lose track of information, relationships, motivations, and events.
I would build a hybrid memory architecture.
Narrative memory architecture
1. Canon database
Source of truth
PostgreSQL or SQLite
Characters, places, events, relationships, established facts, story versions, and rules.
2. Semantic memory
Conceptual retrieval
Qdrant or another vector database
Search for relevant scenes, themes, character histories, lore, and similar narrative material.
3. Knowledge graph
Relationships and causality
Neo4j or PostgreSQL graph-style relationships
Who knows whom, who betrayed whom, which event caused another, and which characters possess particular knowledge.
4. Document repository
Actual creative work
Markdown / Git / local files
Manuscripts, drafts, research, story bibles, outlines, editorial notes, and production briefs.
5. Story state manager
Current narrative state
Structured state snapshots
Character locations, injuries, knowledge, possessions, relationships, open plot threads, and chronological position.
The really powerful feature here is character knowledge tracking.
Imagine your protagonist discovers a secret in chapter 3.
Your antagonist doesn't discover it until chapter 7.
The narrative memory system should know that distinction. When generating chapter 5, the antagonist must not behave as though they already know the secret.
I'd also track:
Every unresolved mystery.
Every promise made to the reader.
Every piece of foreshadowing.
Every significant character decision.
Every relationship change.
Every established world rule.
Every piece of information revealed to the audience versus individual characters.
This is what makes a narrative engine capable of managing novels, trilogies, and multi-season television stories.
7. Add a creative research and storytelling intelligence library
I would not rely exclusively on the LLM's pretrained knowledge of storytelling.
Create a curated library of narrative craft knowledge.
Organize it around concepts, not just books.
Some particularly valuable areas:
Discipline
What to learn
Aristotelian dramatic theory
Plot, reversal, recognition, catharsis
Three-act and five-act structures
Dramatic progression
Hero's Journey
Transformation and archetypes
Save the Cat
Beat structure and pacing
Story Grid
Genre expectations and value shifts
Scene and Sequel
Action, reaction, decision
Kishōtenketsu
Non-conflict-driven narrative structures
Mystery design
Clues, misdirection, revelation
Tragedy
Flaws, inevitability, consequences
Literary fiction
Voice, ambiguity, subtext
Interactive narrative
Agency, branching, consequences
Serial storytelling
Long-term narrative promises and payoffs
I would also build a technique library from the study of excellent fiction, film, television, comics, and games.
Not a database of stories to imitate. A database of why specific storytelling techniques work.
For instance:
How does a mystery conceal information without cheating?
How does a tragic character make increasingly understandable but destructive decisions?
How does a story make an antagonist sympathetic without excusing their actions?
How does a quiet scene generate emotional tension?
How does a seemingly insignificant detail become meaningful 200 pages later?
These are the sorts of questions your specialist agents should learn to answer.
8. Quality evaluation: how to make the LLM write genuinely better
You need a formal narrative evaluation system.
I'd create a scoring framework, but I would not let a numeric score become the ultimate definition of quality.
Here is a starting rubric.
Narrative quality scorecard
Suggested weights — customize against your own writing preferences.
Originality
15%
Does it feel fresh rather than derivative?
Emotional impact
20%
Does it make the reader care?
Character depth
15%
Do characters feel complex and believable?
Plot coherence
15%
Do events follow logically from prior events?
Pacing and tension
10%
Does the story sustain interest?
Prose and voice
10%
Is the writing distinctive and effective?
Thematic depth
10%
Does the narrative have something meaningful to say?
Continuity
5%
Does it respect established canon?
Important: Evaluate at premise, outline, scene, chapter, and manuscript level. The same rubric should not be applied blindly at every stage.
I would use three different types of review:
Analytical review: Structural and logical correctness, continuity, character consistency.
Creative review: Originality, emotional power, voice, surprise, and artistic ambition.
Reader simulation: What would a reader feel, anticipate, question, misunderstand, or find boring?
For the reader simulation, create several reader personas:
The impatient thriller reader.
The emotionally invested reader.
The detail-oriented worldbuilding reader.
The literary reader.
The mystery enthusiast.
Have them independently read the same material and report their experience.
Also maintain a set of 20–50 fixed writing challenges and sample stories. Run these against different model versions and prompts. Track whether a new model or skill actually improves the output.
This is your creative regression testing system.
9. Local LLM strategy: use different models for different jobs
One thing I would strongly recommend: don't make every agent use the same model.
Your homelab should have a model-routing layer.
Role
Model characteristics
Story Architect
Strong reasoning and creative synthesis
World Builder
Long context, structured reasoning
Character Psychologist
Strong psychological and social reasoning
Narrative Writer
Excellent prose generation and instruction following
Story Doctor
Strong critical reasoning, less agreeable
Continuity Editor
Reliable structured extraction and comparison
Literary Editor
Excellent language generation and style control
Reader Simulation
Diverse perspectives and creative interpretation
For local deployment, I'd investigate:
Qwen — general-purpose reasoning and generation candidates.
Llama — general-purpose local model candidates.
Mistral — alternative model family worth benchmarking.
Gemma — another candidate for local creative workflows.
I'd benchmark actual model versions on your own writing challenges rather than assume one family is best.
A useful architecture is:
Local model gateway
Ollama, vLLM, or another inference backend
Model router
Select model based on task, context length, latency, and quality requirements.
Fast model
Idea generation, tagging, extraction
Creative model
Prose, dialogue, character work
Reasoning model
Plot architecture, continuity
Critic model
Evaluation and revision
For particularly important work, have two different models independently propose solutions and a third synthesize their best ideas.
Don't run a five-agent debate for every paragraph. Save multi-agent collaboration for decisions where it genuinely improves quality.
10. Integrate your existing creative production systems
This is where the whole homelab becomes interesting.
Your Narrative Engine becomes the source of creative intent, and your existing tools become specialized production studios.
For example, imagine you create a science-fiction universe.
SFが描いた未来をAIと共に歩む今｜森あざらし

 
Design futuristic sci fi character illustration by Amphares | Fiverr

 
Free AI Storyboard Generator - No Watermark, No Sign Up | Magic Hour

 
Your narrative system produces:
A 100-page story bible.
A complete novel outline.
Character profiles.
A scene-by-scene breakdown.
The dialogue and screenplay.
The thematic and emotional direction.
Then it hands different production packages to your existing systems.
Existing system
Narrative engine provides
Film
Treatment, screenplay, scene descriptions
Music
Character themes, emotional beats, soundtrack briefs
Art
Character descriptions, locations, visual motifs
Comics
Panel scripts, page breakdowns, dialogue
Images
Shot descriptions, composition, visual continuity
One important thing: your visual systems should be able to return information to the narrative system.
For instance, an image might reveal an interesting visual element that inspires a new character or story development.
You want a creative ecosystem, not a one-way assembly line.
11. The actual project roadmap I'd follow
I wouldn't attempt to build everything simultaneously.
I'd build this in five phases.
Implementation roadmap
Phase 1 — Narrative foundation
Start here
Story Development MCP
Narrative Writer skill
Story Architect skill
Story Doctor skill
Structured story templates
Premise-to-outline workflow
Goal: Produce genuinely compelling short stories.
Phase 2 — Story intelligence
Character Intelligence MCP
Worldbuilding MCP
Story bible
Character psychology
Narrative structure library
Creative research library
Goal: Produce coherent, complex stories with depth.
Phase 3 — Persistent narrative memory
Canon database
Vector search
Knowledge graph
Timeline manager
Character knowledge tracking
Continuity MCP
Goal: Support novels, trilogies, and serialized fiction.
Phase 4 — Creative intelligence
Multi-model orchestration
Independent critics
Reader simulation
Quality scorecards
Revision loops
Creative regression testing
Goal: Improve the actual quality of creative output.
Phase 5 — Creative ecosystem
Film integration
Music integration
Art integration
Comics integration
Cross-medium narrative adaptation
Unified creative project management
Goal: Turn stories into complete creative productions.
12. What I would actually build first: the Narrative Studio
I'd give the whole thing a dedicated interface, rather than making it another collection of MCP tools.
Imagine opening a project and seeing:
Narrative Studio
Creative project workspace
Concept development
ACTIVE PROJECT
The Last Signal
A science fiction mystery about a civilization receiving messages from its own future.
Science Fiction
Mystery
Psychological Drama
Creative workspace
Concept Lab
Explore premises
World Builder
Build universes
Characters
Character development
Plot Architect
Plot and structure
Writing Room
Scenes and chapters
Story Doctor
Critique and improve
Timeline
Events and continuity
Story Bible
Canon and knowledge
Current narrative pipeline
Story development
3 / 6 stages
Concept approved · Characters developed · World established · Plot pending
This becomes the central interface through which you direct the entire creative process.
My final recommendation: five things that matter most
If I were investing engineering time in this project, these would be my priorities:
Story Architect: The ability to create truly interesting, original, structurally sound narratives.
Narrative Writer: The ability to write beautiful, emotionally compelling prose with a distinctive voice.
Story Doctor: The ability to recognize mediocre writing and explain how to improve it.
Narrative Memory: The ability to preserve canon, character knowledge, timelines, and long-term story continuity.
Creative Process Orchestration: The ability to move from an initial idea to a finished, revised, production-ready story.
The MCP layer is the plumbing. The skills are the expertise. The agents are the specialists. The workflow is the creative discipline. The memory is the institutional knowledge.
All five matter.
13. A few architectural references
These are useful starting points for implementing the infrastructure:
MCP server concepts  — tools, resources, and prompts.
MCP architecture  — how to organize your servers and host.
Official MCP specification  — protocol details and capabilities.
One thing I'd like to establish before designing the actual build
I think there's a significant distinction between two kinds of narrative systems:
A. The literary storytelling engine
Optimized for novels, short stories, literary fiction, fantasy, science fiction, mysteries, thrillers, character-driven stories, and genuinely excellent prose.
B. The transmedia narrative engine
Optimized for building entire fictional universes, franchises, interconnected storylines, lore, characters, and narratives that can be adapted into films, TV, comics, games, music, and books.
My instinct is that you want both, with literary storytelling as the underlying intelligence and transmedia production as the larger ecosystem.
Is that the direction you'd like to build toward?

