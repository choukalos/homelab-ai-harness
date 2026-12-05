> Source: ChatGPT conversation export (insight doc), 2026-11-29 — raw transcript, unedited.
> Consumed by `docs/creative-studio/smoke-run-plan.md` (Creative Studio plan — retired from repo root 2026-12-05), the R10 gap
> analysis, and R15 (OSS evaluation). Renamed from
> `chatgpt_insights_comicbook_process.md` for the docs/research/ home
> (plan §8 housekeeping).

Oh, this is another fantastic use case for your home lab. And I think there's an opportunity to build something much more powerful than a simple AI comic generator.
I'd build an AI Graphic Novel Studio: a collection of specialized agents that collectively operate like a comic-book publishing team.
The biggest mistake people make when creating comics with AI is treating every panel as an independent image-generation request.
That's why they end up with:
Characters whose faces change between panels.
Different clothing from one scene to another.
Inconsistent body proportions.
Speech bubbles that look terrible.
Backgrounds that change randomly.
Stories that look like collections of unrelated AI images rather than actual comics.
The solution is to treat a graphic novel as a structured production project, with a script, visual bible, character references, locations, panel descriptions, layouts and quality-control stages.
My central recommendation: separate storytelling, art direction, image generation, page composition and publishing into different specialized agents.
The image-generation model is only one component of the system. The real magic is in the orchestration and consistency management.
1. The AI Graphic Novel Studio architecture
Here's the architecture I would build.
Creative Director Agent
Story direction · Creative decisions · Production management
Story Architect
Plots, arcs, characters
Comic Scriptwriter
Scenes, panels, dialogue
Art Director
Visual style, references
Character Designer
Character consistency
Illustration Agent
Image generation
Page Layout Agent
Panels, lettering, pacing
Continuity Editor
Visual and story QA
Publishing Agent
PDF, CBZ, print files
Finished Graphic Novel
High-resolution pages · PDF · CBZ · EPUB · Print-ready files
I would make this a project-oriented workflow, rather than allowing agents to simply pass unstructured text back and forth.
Every comic should have a persistent project database containing its characters, locations, scripts, image references, approved artwork and production history.
2. The image-generation engines
This is arguably the most important technical decision.
You want an image-generation system that can produce beautiful artwork while maintaining the same characters across dozens or hundreds of panels.
I would investigate these options:
2. Image-generation engines I would use
I would make ComfyUI the central image-generation engine.
Comfy UI — Installation Basics. The not too technical view of… | by Chris Green | Diffusion Doodles | Medium

 
ComfyUI
Recommended foundation
Local image generation.
Reusable workflows.
Character references and LoRAs.
ControlNet and pose control.
Inpainting and image editing.
API and MCP integration.
Official repository and documentation 
Why ComfyUI? Because you can create a different generation workflow for each kind of comic artwork, then have your LLM select the appropriate workflow.
The models and technologies I'd investigate
fofr (@fofrAI) on X

 
FLUX.1 Kontext
Great candidate for maintaining character identity while editing existing images, changing environments and correcting details.
Black Forest Labs model information 
Qwen-Image-Edit – Advanced Semantic Image Editing

 
Qwen Image Edit
Useful for modifying existing artwork, correcting individual elements and iterative image editing.
ComfyUI supported models 
"Portrait, brunette character with blo..." | Gallery | Stablecog

 
SDXL
A mature ecosystem for comic illustration, specialized checkpoints, character LoRAs, poses and ControlNet workflows.
Create Consistent Characters in ComfyUI with IPAdapter FaceID Plus

 
IP-Adapter / PuLID / ControlNet
These are conditioning and control technologies rather than standalone image generators.
IP-Adapter: image references.
PuLID: identity-oriented conditioning.
ControlNet: pose, depth, composition and structural guidance.
One distinction matters: FLUX Kontext is excellent for iterative editing, but its open-weight Dev version has a non-commercial license. Don't assume that all model variants have the same licensing. 

GitHub
+1
For your first production workflow, I'd use one primary illustration checkpoint, one editing workflow, and reference conditioning. Avoid constantly switching image models halfway through a book.
Character consistency: your biggest technical investment
I would create a dedicated character asset system.
For every main character, generate an approved character sheet:
Black hair Men - comic marvel  | image created by mcg.97 | Tensor.Art

 
ArtStation - expression sheet , TB Choi | Character design animation, Drawing face expressions, Cartoon expression

 
Cosmic Treadmill: A Look At JUPITER'S LEGACY Part 1 (Issues 1-3) at FORCES OF GEEK — claynferno

 
Each character should have:
Front, side and back views.
Facial close-ups.
Expression sheet.
Full-body poses.
Clothing and accessories.
Color palette.
Height and body proportions.
Distinguishing characteristics.
Approved reference images.
Optional dedicated character LoRA.
Then create a permanent character identity record.
For example:

json
{
  "character_id": "char_001",
  "name": "Marcus Vale",
  "appearance": {
    "age": 38,
    "hair": "short dark brown",
    "eyes": "hazel",
    "build": "athletic",
    "distinguishing_features": [
      "scar above left eyebrow"
    ],
    "clothing": [
      "worn black leather jacket",
      "dark grey shirt",
      "black boots"
    ]
  },
  "visual_reference": [
    "front.png",
    "side.png",
    "expression_sheet.png"
  ],
  "approved": true
}
Every panel featuring Marcus should automatically retrieve his approved character reference and identity description.
Don't rely exclusively on repeating a character description in prompts. Use visual references, consistent checkpoints, controlled poses and, where appropriate, trained character LoRAs.
Also maintain separate references for locations, vehicles, props and recurring environments.
3. The MCP servers I would build
I'd organize the tools into six logical MCP servers. You don't necessarily need six separate processes; you can implement them as six modules in one Python service initially.
MCP 1: Story development
This is your writers' room.
Tool
Function
create_story_concept
Turn an idea into a story premise
develop_story_arc
Create the beginning, middle and ending
create_character
Develop a character
create_character_relationships
Track relationships and conflicts
create_world_bible
Define the fictional universe
create_chapter_outline
Break a story into chapters
revise_story
Revise plot elements
check_story_continuity
Find contradictions
I would also implement a persistent story bible, so your LLM doesn't forget that a character lost an arm in chapter three when writing chapter seven.
MCP 2: Comic scripting and storyboarding
This server turns stories into actual comics.
This is a critical distinction: a novel is not a comic script.
A comic needs deliberate visual storytelling, pacing, composition and panel transitions.
Tools:
Tool
Function
create_comic_script
Convert a chapter into a comic script
create_page_breakdown
Divide scenes into pages
create_panel_breakdown
Define each panel
create_camera_direction
Specify shots and camera angles
create_panel_dialogue
Generate dialogue
create_caption
Generate narration
create_sfx
Create sound effects
check_page_pacing
Evaluate panel pacing
check_dialogue_overflow
Detect overcrowded panels
I would insist that every panel has a structured specification.
For example:

json
{
  "page": 4,
  "panel": 2,
  "shot": "medium close-up",
  "camera_angle": "low angle",
  "characters": ["char_001"],
  "location": "warehouse_001",
  "action": "Marcus slowly raises his head",
  "expression": "determined but exhausted",
  "lighting": "dramatic side lighting",
  "dialogue": [
    {
      "speaker": "Marcus",
      "text": "I'm not finished yet.",
      "type": "speech"
    }
  ],
  "composition": "character on right third",
  "aspect_ratio": "4:3"
}
Your image generator should receive the visual portion of this specification. Your lettering engine should receive the dialogue portion.
Don't ask an image generator to render the entire page, including all its dialogue, as one flat image.
MCP 3: Character and asset management
This is the consistency engine.
Tools:
create_character_sheet
approve_character_design
get_character_reference
get_character_references
create_character_lora
create_location_reference
create_prop_reference
register_visual_asset
compare_character_consistency
get_project_visual_bible
The server should have an asset registry.
I'd use PostgreSQL for metadata and MinIO for the actual image files.
One important rule: approved assets should be immutable versions. If you change a character's costume, create a new approved version instead of silently overwriting the original.
MCP 4: Illustration and image generation
This is the ComfyUI integration.
Tools:
Tool
Purpose
generate_character_sheet
Create character reference artwork
generate_panel
Generate a comic panel
generate_panel_variations
Produce alternative compositions
edit_panel
Modify existing artwork
inpaint_panel
Correct a specific region
apply_pose_reference
Use pose conditioning
apply_character_reference
Preserve character appearance
generate_background
Create scene backgrounds
generate_cover_art
Create cover artwork
upscale_panel
Increase resolution
get_generation_status
Track rendering jobs
I'd expose named workflows instead of allowing the LLM to build arbitrary ComfyUI graphs on the fly.
For example:

text
comic_character_sheet
comic_panel_wide
comic_panel_closeup
comic_panel_action
comic_panel_two_characters
comic_panel_background
comic_panel_inpainting
comic_cover
comic_upscale
Each workflow has validated inputs, model versions, reference slots and output specifications.
This makes your system predictable and reproducible.
MCP 5: Page composition and lettering
This is where you turn illustrations into actual comic pages.
I'd use:
Pillow for image composition.
OpenCV for image processing and detection.
Inkscape for vector artwork.
Krita for manual artwork corrections.
Clip Studio Paint as an optional professional finishing environment.
Tools:
create_page_layout
place_panel
resize_panel
create_speech_bubble
create_thought_bubble
create_caption_box
create_sound_effect
fit_dialogue_to_bubble
render_comic_page
export_layered_page
Very important: speech bubbles and lettering should be rendered programmatically, not baked into your generated artwork.
This gives you:
Perfect spelling.
Editable dialogue.
Consistent typography.
Easy translations.
Correct bubble placement.
The ability to change dialogue without regenerating the illustration.
MCP 6: Quality control and publishing
Tools:
evaluate_panel
evaluate_character_consistency
evaluate_visual_continuity
evaluate_page_composition
evaluate_dialogue_readability
evaluate_story_continuity
approve_page
export_pdf
export_cbz
export_print_package
generate_cover
create_comic_metadata
The agent should never silently approve a page that has obvious visual problems.
I'd have it produce a quality report for every page.
4. The skills I would create
This is where I would spend a lot of time.
MCP servers are the hands. Skills are the knowledge and operating procedures.
I'd create a directory structure something like this:

text
comic-studio/
│
├── skills/
│   ├── graphic-novel-director/
│   ├── story-architect/
│   ├── comic-storytelling/
│   ├── comic-scriptwriting/
│   ├── character-development/
│   ├── visual-bible-management/
│   ├── comic-art-direction/
│   ├── comic-prompt-engineering/
│   ├── character-consistency/
│   ├── visual-composition/
│   ├── camera-direction/
│   ├── comic-lettering/
│   ├── page-layout/
│   ├── visual-continuity/
│   ├── comic-quality-control/
│   ├── graphic-novel-publishing/
│   └── intellectual-property-compliance/
│
├── templates/
│   ├── story-bible.json
│   ├── character-sheet.json
│   ├── location-sheet.json
│   ├── comic-script.json
│   ├── panel-specification.json
│   └── page-layout.json
│
└── workflows/
    ├── character-creation/
    ├── chapter-production/
    ├── panel-generation/
    ├── page-assembly/
    └── publishing/
The eight skills I'd prioritize
Skill
Responsibility
graphic-novel-director
Manage the whole production
story-architect
Build compelling narratives
comic-storytelling
Convert prose into visual storytelling
character-consistency
Preserve visual identity
comic-art-direction
Define the artistic style
comic-prompt-engineering
Produce strong panel prompts
visual-continuity
Catch story and artwork inconsistencies
comic-quality-control
Evaluate and improve pages
One skill deserves special attention: comic storytelling
This skill should teach the agent the language of comics.
It needs to understand:
Establishing shots.
Close-ups and extreme close-ups.
Over-the-shoulder shots.
Wide shots.
Splash pages.
Panel transitions.
Gutter spacing.
Visual pacing.
Silent panels.
Reaction shots.
Page-turn reveals.
Dramatic reveals.
Visual metaphors.
For example, an ordinary prose description might say:
Marcus enters the warehouse and discovers that his brother is waiting for him.
A good comic writer might turn that into:
Wide shot of an abandoned warehouse.
Close-up of Marcus's hand gripping the door handle.
View from behind Marcus as the door opens.
Shadowy silhouette in the distance.
Close-up of Marcus's eyes widening.
Reveal: his brother standing under a flickering overhead light.
That is visual storytelling. The agent must understand that the sequence of images is just as important as the dialogue.
Another important skill: art direction
I would make the art director responsible for a locked visual style guide.
For example:

text
ART DIRECTION

Medium:
Western graphic novel illustration.

Rendering:
Detailed ink linework with painted digital shading.

Color:
Muted cinematic palette.

Lighting:
High contrast, dramatic directional lighting.

Anatomy:
Grounded, realistic human proportions.

Composition:
Cinematic framing and expressive facial acting.

Environments:
Highly detailed, atmospheric backgrounds.

Consistency:
Same character design, proportions, clothing,
and rendering style throughout the entire book.
This guide should be applied to every illustration request.
You should be able to switch between completely different projects without carrying visual characteristics from one book into another.
5. The production process I'd follow
This is the most important part of the entire architecture.
I would use a page-at-a-time production workflow with human approval gates.
Graphic novel production pipeline
Concept development
User provides the premise, genre, intended audience and desired length.
Deliverable: story concept and creative brief.
World building
Develop the fictional universe, locations, history, rules and supporting cast.
Deliverable: world bible.
Character development
Generate character descriptions, character sheets, expressions, poses and costumes.
Deliverable: approved character asset library.
Human approval gate
Story development
Write the plot, character arcs, chapter outlines and scene breakdowns.
Deliverable: complete story bible.
Comic scripting
Convert the story into page-by-page and panel-by-panel scripts.
Deliverable: structured comic script.
Visual storyboarding
Establish page composition, panel sizes, camera angles, character positions and pacing.
Deliverable: rough storyboard.
Human approval gate
Panel illustration
Generate each panel using ComfyUI, approved character references and the art direction guide.
Deliverable: approved panel artwork.
Page assembly
Arrange the panels, add borders, speech bubbles, dialogue, captions and sound effects.
Deliverable: complete comic page.
Quality control
Check character consistency, visual continuity, spelling, dialogue, composition and image quality.
Deliverable: page QA report.
Human approval gate
Publishing
Export print-quality pages, digital PDF, CBZ archive and editable source files.
I'd also establish a rule: the next page shouldn't be generated until the previous page's artwork and dialogue are approved.
That prevents errors from multiplying across an entire chapter.
6. An interesting discovery: you may not need to build everything yourself
I found several projects that are directly relevant to this architecture.
These are worth evaluating before writing your own MCP implementation.
AI Manga Studio | أنشئ صفحات مانغا ولوحات وشخصيات

 
1. TT_AutoManga
Closest match to your goal
This is particularly interesting because it advertises:
28 MCP tools.
30 REST endpoints.
Agent skill.
Storyboard generation.
Character and asset management.
Panel image generation.
Speech bubbles and lettering.
PDF and ZIP exports.
It is explicitly designed for agent-driven comic creation.
GitHub repository 
AI漫画Studio | AI漫画制作・自動生成ツール — あらすじから漫画を全自動作成

 
2. Manga Studio
Another interesting local-first project.
Features include:
FastAPI backend.
ComfyUI integration.
Character reference management.
LoRA support.
Panel regeneration.
Layer compositing.
Automatic lettering.
GitHub repository 
Create Stunning Manga and Comics with AI: A Dashtoon Studio Guide

 
3. Comic Pipeline
Interesting for the outline-to-comic workflow.
It connects:
Story generation.
Storyboarding.
ComfyUI.
Manga Editor Desu.
Page composition.
GitHub repository 
AI-Powered Comic Generator by Nitin Bhatnagar on Dribbble

 
4. Agent Comic Kit
Especially interesting for human-in-the-loop production.
It emphasizes:
Approved character sheets.
Individual page generation.
Panel corrections.
Editable lettering.
Exact output formats.
GitHub repository 
Production Report: l'héritage en couleur - David Revoy

 
5. Krita AI Diffusion
A useful artist-facing editing environment that can connect to ComfyUI.
ComfyUI ecosystem 
My suggestion: investigate TT_AutoManga first. It may already cover a substantial portion of the MCP and orchestration layer you're thinking about.
I would inspect its repository, installation requirements, security, license, workflow quality and ability to use your preferred models before adopting it. Don't assume that a project advertising 28 MCP tools necessarily provides production-grade output.
7. How I'd structure the Docker environment
I'd keep this separate from the music production stack logically, but reuse infrastructure wherever practical.
AI Graphic Novel Studio — Docker services
LLM / Agent Orchestrator
Your existing agent infrastructure
Existing
ComfyUI
Image generation and editing
8188
Comic MCP Server
Creative production tools
8010
Story MCP Server
Stories, scripts and continuity
8011
Asset MCP Server
Characters, props and references
8012
Page Composer
Panels, speech bubbles and lettering
8013
PostgreSQL
Project and production metadata
5432
MinIO
Artwork, references and project files
9000
Comic Studio UI
Review, edit and approve pages
8081
Suggested project storage:

text
/comic-studio/
│
├── projects/
│   └── project-001/
│       ├── story-bible/
│       ├── characters/
│       │   ├── char-001/
│       │   └── char-002/
│       ├── locations/
│       ├── props/
│       ├── scripts/
│       ├── storyboards/
│       ├── chapters/
│       │   └── chapter-001/
│       │       ├── page-001/
│       │       │   ├── storyboard/
│       │       │   ├── panels/
│       │       │   ├── lettering/
│       │       │   └── final/
│       │       └── page-002/
│       ├── covers/
│       ├── exports/
│       └── metadata/
│
├── models/
├── workflows/
├── skills/
└── backups/
I would also make every generated image traceable to its source prompt, workflow version, model, seed and reference assets.
This is invaluable when you need to regenerate one panel six months later.
8. What does great output actually look like?
I would build quality control around five dimensions.
Comic production quality rubric
Storytelling and pacing
9/10
Character consistency
9/10
Artwork and illustration
9/10
Panel composition
8/10
Lettering and readability
9/10
Example acceptance criteria
No unexplained character appearance changes.
No missing or duplicated dialogue.
No text outside its intended bubble.
No accidental panel cropping.
No broken narrative transitions.
No obvious anatomy or rendering defects.
I'd have a vision-language model inspect every page against the approved character sheets and the script.
However, automated evaluation is not enough. You need a visual review interface where you can compare the generated page against its storyboard and request changes.
The most useful feature would be something like:
Panel 3 looks good, but Marcus's face is wrong. Keep the background, pose and composition exactly the same. Correct his facial appearance to match his approved character sheet.
The agent should edit just that panel, rather than regenerating the whole page.
9. My recommended implementation roadmap
I'd build this in seven phases.
Phase
Deliverable
1
ComfyUI image-generation infrastructure
2
Character sheets and visual bible
3
Story architect and comic scriptwriter
4
Panel-by-panel generation
5
Page layout and lettering
6
Visual QA and approval interface
7
Full book publishing pipeline
The first milestone I'd aim for: Give your LLM a one-paragraph story premise and have it produce a professionally structured, five-page comic with consistent characters, deliberate panel layouts, proper lettering and a downloadable PDF.
Then expand from five pages to a full issue, and eventually a graphic novel.
10. Three decisions I'd like to make before designing your implementation
I think there are a few architectural choices that will substantially change which models, workflows and skills we build.
1. What type of comics are you interested in creating?

Western graphic novels (Marvel/DC-style visual language, original characters)

Japanese manga

Manhwa / Korean webtoons

European graphic novels

Cartoon / illustrated children's books

A mixture of styles
2. What finished format do you envision?

Traditional comic books — individual pages, panels and speech bubbles

Long-form graphic novels

Vertical scrolling webtoons

All of the above
3. Where should image generation happen?

Fully local — ComfyUI and open-weight models

Mostly local, with cloud fallback

Hybrid — best available image generation, local or cloud
4. How autonomous should the studio be?

Human approval of every page

Approve characters and story, then generate entire chapters

Fully autonomous generation, review only at the end

A mixture, depending on the project
Anything else? Optional creative goals or infrastructure details.

One final thought: I'd actually design the music studio and graphic novel studio as siblings under a larger Home Lab Creative Studio architecture. They could eventually share project management, asset storage, agent orchestration and publishing infrastructure. Imagine producing a graphic novel and having your music-production agent create its original soundtrack, opening theme and character themes.
That's when your home lab starts becoming a genuinely interesting creative production company.


