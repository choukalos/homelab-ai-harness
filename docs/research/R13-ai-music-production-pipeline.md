> Source: ChatGPT conversation export (insight doc), 2026-11-29 — raw transcript, unedited.
> Consumed by `docs/creative-studio/smoke-run-plan.md` (Creative Studio plan — retired from repo root 2026-12-05) and the
> R10 gap analysis. Renamed from `chatgpt_insights_song_process.md` for the
> docs/research/ home (plan §8 housekeeping).

If you want your home lab's LLM system to produce songs that sound like they came out of Suno.ai, I would build a local AI music-production pipeline rather than trying to make one LLM do everything.
The key architectural decision is this:
Use an LLM as the songwriter, creative director, producer, and project manager. Use specialized audio models as the musicians, singers, and recording studio.
Your LLM should be able to take a simple request such as:
Make me a dark, cinematic alternative rock song about someone who has lost everything but refuses to give up. Male vocals, emotional verses, explosive chorus, professional production, approximately three minutes.
And orchestrate the entire process:
Develop the musical concept.
Write lyrics.
Define genre, instrumentation, tempo, mood, and vocal characteristics.
Generate the music.
Evaluate the result.
Regenerate sections that aren't good enough.
Produce a final mastered audio file.
Save the song, lyrics, prompts, metadata, and artwork in your music library.
I would approach this as a small autonomous AI record label running inside your home lab.
1. The music-generation stack I would use
As of November 2026, there are several interesting local music-generation options. I would start with ACE-Step 1.5.
Ace-Step 1.5: The TRUE SUNO alternative that's local, free, fast, and open source! · Pinokio

 
1. ACE-Step 1.5
My first choice
Full songs with lyrics and vocals.
Genre and style conditioning.
Song extension, repainting and cover workflows.
Local REST API and Python integration.
MIT license listed by its current repository.
GitHub and installation  · ACE-Step ecosystem 
HeartMula AI music generation — HUNT0

 
2. HeartMuLa
Alternative full-song generation engine.
Useful for comparing musical interpretations.
Supports vocals and multilingual music.
Apache 2.0 licensing is reported for the project.
Project and ecosystem 
Stable Audio - Generative AI for music & sound fx

 
3. Stable Audio
Instrumental music.
Background textures and sound design.
Loops and musical transitions.
Useful for filling gaps in a production.
Audio generation ecosystem 
The Rundown AI (@TheRundownAI) on X

 
4. MusicGen
Instrumental concepts and musical sketches.
Melody-conditioned generation.
Useful for experimenting with arrangements.
Non-commercial weights
Check the model-weight license before using it in commercial projects.
Model and licensing comparison 
My recommendation is to start with ACE-Step, then add HeartMuLa as a second generator. You want multiple generation engines so your agent can compare outputs instead of assuming one model always produces the best song.
2. The MCP tooling I would build
I would divide the tools into five MCP servers or logical tool groups.
Your AI music production architecture
Home Lab LLM / Music Producer Agent
Creative direction · Planning · Decisions · Quality control
Songwriting MCP
Lyrics, hooks, structure
Music Generation MCP
ACE-Step, HeartMuLa
Audio Engineering MCP
Stems, EQ, mastering
Music Intelligence MCP
BPM, key, analysis
Library MCP
Files, metadata, catalog
Final Music Library
WAV · FLAC · MP3 · Lyrics · Artwork · Project files
MCP server 1: Songwriting and creative direction
This server doesn't generate audio. It creates the creative specification that gets passed to the music engine.
Tools I would expose:
Tool
Purpose
create_song_brief
Turn an idea into a song concept
generate_lyrics
Write complete lyrics
revise_lyrics
Improve verses and choruses
create_song_structure
Define intro, verse, chorus, bridge, outro
generate_style_prompt
Create the music-generation prompt
create_song_metadata
Genre, mood, BPM, key, language
I would make the output structured JSON, rather than free-form text.
For example:

json
{
  "title": "Ashes in the Rain",
  "genre": ["alternative rock", "cinematic rock"],
  "mood": ["dark", "emotional", "defiant"],
  "tempo": 112,
  "vocal": {
    "type": "male",
    "character": "gritty, expressive",
    "delivery": "intimate verses, powerful chorus"
  },
  "instruments": [
    "distorted electric guitar",
    "live drums",
    "bass guitar",
    "cinematic strings"
  ],
  "structure": [
    "intro",
    "verse 1",
    "pre-chorus",
    "chorus",
    "verse 2",
    "chorus",
    "bridge",
    "final chorus",
    "outro"
  ]
}
MCP server 2: Music generation
This is the most important server.
I would expose:
generate_song
generate_song_variations
extend_song
regenerate_section
generate_instrumental
generate_with_lyrics
generate_cover_version
get_generation_status
get_generation_result
cancel_generation
The server should abstract away the underlying music model.
For example:

json
{
  "engine": "ace-step",
  "task": "generate_song",
  "lyrics": "...",
  "style_prompt": "...",
  "duration_seconds": 210,
  "instrumental": false,
  "variations": 3
}
The agent shouldn't need to understand how ACE-Step or HeartMuLa internally works.
It should simply request a song.
Implementation recommendation: Start with the ACE-Step REST API and write a thin MCP wrapper around it. Add other engines through adapters.
There is also an interesting project worth investigating: Soundbox . It advertises a self-hosted audio-generation platform with an MCP server, REST API, music generation, stem separation and other audio tools. It may save you considerable development time, although I would review its security, model support and licensing before putting it into your production environment.
MCP server 3: Audio engineering
This is what separates a basic music generator from an actual music-production pipeline.
I would build around:
FFmpeg — format conversion, trimming, mixing, encoding.
Demucs — vocals, drums, bass and other stems.
librosa — tempo, beat and musical analysis.
Essentia — musical features and audio descriptors.
REAPER — optional advanced mixing and mastering.
Expose these MCP tools:
Tool
Purpose
analyze_audio
Analyze a generated song
detect_bpm
Determine tempo
detect_key
Estimate musical key
separate_stems
Extract vocals and instruments
normalize_audio
Normalize loudness
trim_audio
Remove unwanted silence
convert_audio
Convert WAV, FLAC, MP3
master_audio
Apply mastering chain
compare_audio_versions
Compare different generations
MCP server 4: Music quality control
This is where I'd put a little more engineering effort.
You don't want your agent generating 20 songs and deciding that all 20 are finished.
Give it tools to evaluate:
Is the song complete?
Are there missing or repeated lyrics?
Are the vocals intelligible?
Does the chorus have enough impact?
Is the audio clipping?
Is the ending abrupt?
Is the arrangement consistent?
Does the final output match the original brief?
I would use a combination of audio analysis, speech/lyrics transcription and LLM evaluation.
Importantly, don't let an LLM's subjective quality score be your only quality measure. Use measurable audio metrics alongside listening and human approval.
MCP server 5: Music library management
Treat every generated song as a real production project.
I would use:
PostgreSQL for song metadata and production history.
MinIO or filesystem storage for audio assets.
MusicBrainz Picard or beets for optional library organization.
A simple web UI for reviewing and approving songs.
Expose:
save_song_project
search_song_library
get_song_history
get_song_assets
update_song_metadata
archive_song
export_song
Every generation should be traceable back to its original creative brief and model configuration.
3. The agent skills I would create
MCP tools give the LLM capabilities. Skills teach it how and when to use those capabilities.
I would create the following skills in your agent's skill directory.
Skill
What it teaches the agent
music-producer
Act as an experienced music producer
songwriting
Write compelling lyrics and hooks
music-theory
Understand tempo, key, chords and arrangement
genre-specialist
Understand genre conventions
vocal-direction
Describe singing delivery and vocal character
music-prompt-engineering
Create effective music-generation prompts
audio-quality-control
Evaluate generated audio
audio-mastering
Prepare finished music
stem-engineering
Separate and process instruments
music-library-manager
Organize projects and metadata
album-production
Produce cohesive albums and EPs
music-rights-compliance
Check model licenses, samples and usage rights
Five particularly important skills
1. music-producer
This should be your master skill.
It teaches the LLM to behave like a record producer rather than a chatbot.
Instructions might include:
Always develop a creative brief before generating.
Never send vague prompts to the music engine.
Make musical decisions based on the requested emotional experience.
Generate multiple candidates.
Evaluate the candidates before choosing.
Maintain consistency between lyrics, instrumentation and vocal delivery.
Don't finalize a track without quality control.
2. music-prompt-engineering
This is particularly important for achieving Suno-like results.
Teach the agent to construct prompts around:
Genre and subgenre.
Era and production aesthetic.
Vocal delivery.
Instrumentation.
Rhythm and tempo.
Song structure.
Emotional progression.
Production characteristics.
Dynamics and transitions.
For example, instead of:
Rock song about heartbreak.
Have it generate:
Modern cinematic alternative rock, 112 BPM, minor-key atmosphere, intimate gritty male lead vocals, restrained piano and atmospheric electric guitars in the opening, driving live drums entering during the first chorus, layered distorted guitars, soaring melodic chorus, emotionally intense bridge, powerful final chorus with backing harmonies, polished professional studio production.
The skill should also know how to create structured lyric sections:

text
[Intro]
[Verse 1]
[Pre-Chorus]
[Chorus]
[Verse 2]
[Pre-Chorus]
[Chorus]
[Bridge]
[Final Chorus]
[Outro]
3. genre-specialist
I would build a genre knowledge base.
For example:
Alternative rock
Country
Modern country rock
Synthwave
1980s pop
Cinematic orchestral
Metal
Indie folk
EDM
Hip-hop
Blues
Gospel
Jazz
Each genre should have its own guidance about instruments, rhythm, vocal characteristics, arrangements and production.
This will help the LLM make much more informed decisions.
4. audio-quality-control
Give it a checklist and a scoring system.
Example song evaluation rubric
Vocal quality
8/10
Lyrics and intelligibility
9/10
Musical arrangement
8/10
Production quality
7/10
Emotional impact
9/10
Song structure
8/10
Illustrative overall score
8.2/10
Example evaluation only, not an actual audio assessment.
I would set an initial acceptance threshold of 8/10, with no individual category below 6. The agent should identify specific shortcomings and attempt another generation or targeted edit.
5. album-production
This is where things become really interesting.
Rather than creating disconnected songs, the agent can produce:
An album concept.
A track list.
A consistent musical identity.
Recurring instrumentation.
A coherent emotional journey.
Track-to-track transitions.
Album artwork and descriptions.
It becomes an AI album producer.
4. The actual production workflow
This is the process I would implement.
Autonomous song production pipeline
Creative brief
User describes the song. Producer agent identifies genre, mood, theme and intended audience.
Songwriting
Generate lyrics, hooks, chorus, structure and title. Run a lyric review.
Musical direction
Create the structured generation specification, including instrumentation, tempo, vocal direction and production style.
Audio generation
Submit three variations to ACE-Step. Save job IDs and generation settings.
Quality evaluation
Analyze the audio, transcribe vocals and compare each candidate with the creative brief.
Regeneration
Select the strongest candidate. Regenerate or edit problematic sections when supported by the engine.
Audio engineering
Process stems if needed, trim, mix, normalize and master.
Final approval
Present the best version for human listening and approval.
Publishing and archiving
Save final audio, lyrics, artwork, prompts, model versions and production history.
One important design decision: generation and mastering should be separate stages. Don't automatically apply heavy mastering to every generation. Sometimes the source audio is already appropriately balanced.
5. Suggested home lab deployment
I'd use Docker containers and keep the music-generation GPU workload isolated from your LLM inference workload.
Suggested Docker service layout
LLM / Agent
Your existing LLM and agent orchestration
Existing
ACE-Step
Primary music generation
7860
HeartMuLa
Secondary music generation
7861
Music MCP
Orchestrates music engines
8001
Audio MCP
FFmpeg, Demucs, librosa, mastering
8002
PostgreSQL
Projects, metadata and history
5432
MinIO
Audio and artwork object storage
9000
Music UI
Song review and library interface
8080
I would organize persistent storage like this:

text
/music-lab
    /projects
        /ashes-in-the-rain
            /brief
            /lyrics
            /prompts
            /generations
            /stems
            /mixes
            /masters
            /artwork
            /metadata

    /library
        /singles
        /albums
        /playlists

    /models
        /ace-step
        /heartmula

    /logs
    /backups
Keep model weights and generated audio on persistent volumes. Use job queues for generation because GPU inference can take time.
Also, don't expose your MCP servers directly to the internet. Keep them on your private network, authenticate service-to-service requests, and give the agent access only to the folders and operations it needs.
6. Hardware considerations
The GPU is going to be the biggest factor in how enjoyable this system is.
Hardware
What I'd target
8 GB VRAM
Smaller music models and lighter configurations
12 GB VRAM
ACE-Step configurations with appropriate offloading
16 GB VRAM
More comfortable generation experimentation
24 GB VRAM
Larger models, multiple configurations and better headroom
48 GB+ VRAM
More ambitious models and concurrent workloads
ACE-Step 1.5 has smaller and larger model configurations. Its repository documents a 4B XL variant with at least 12 GB VRAM using offloading, and recommends 20 GB or more. 

GitHub
+1
I would avoid running two large generation jobs simultaneously on one GPU initially. Queue them instead.
7. How I would actually build this, in phases
Don't build all five MCP servers immediately.
Phase
Build
Result
1
ACE-Step + REST API
Generate songs
2
Music Producer skill + Songwriting skill
Generate complete creative briefs and lyrics
3
Music Generation MCP
Let your LLM generate songs
4
Audio Engineering MCP
Process, separate and master tracks
5
Quality Control skill
Automatically evaluate candidates
6
Library MCP
Store and retrieve productions
7
Album Production skill
Produce entire albums
Your first milestone should be simple:
Give your LLM one sentence and have it return three complete, playable song candidates with lyrics and metadata.
Once that works reliably, build the rest.
8. A few things I would be careful about
Licensing: Check the actual model-weight license, not just the software repository license. ACE-Step, MusicGen, YuE and commercial-oriented models have different terms. 

ai-opensource.com
+1
Voice cloning: Don't clone identifiable singers without authorization. Build original vocal identities instead.
Copyright: Don't instruct the model to reproduce an existing song or closely imitate a particular artist. Use descriptive musical characteristics.
Reproducibility: Record model versions, prompts, seeds and generation parameters.
Human approval: Keep final release approval under your control.
9. One more thing: I would build a Music Producer agent, not just a collection of tools
Ultimately, I would want to be able to talk to your home lab like this:
You
Make me a 10-song country rock album. I want something emotionally powerful, with storytelling, big choruses, male vocals, acoustic guitars, electric guitars and modern Nashville-style production.
AI Music Producer
I'll develop the album concept, create ten distinct songs, establish a consistent sound, generate multiple candidates, evaluate the tracks and prepare the final album for your approval.
Production project
Album
Roads We Leave Behind
Songs
10
Genre
Country rock
Generation engine
ACE-Step
Variations
3 per song
30 initial song candidates, followed by evaluation, selection and production.

