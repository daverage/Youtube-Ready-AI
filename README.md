# youtube-ready-ai

Turn one local video file into a complete YouTube publishing pack — transcript, captions, chapters, title options, description, and hashtags — with a single command or a drag-and-drop web UI. Thumbnail planning is available as an explicit follow-up step.

## Why this exists

Publishing a video to YouTube properly means writing a transcript, captions, chapter markers, a description, a title that isn't clickbait-but-still-gets-clicked, some hashtags, and a thumbnail — every time, for every video. Doing that by hand is slow. Doing it with a cloud AI service means uploading your (possibly unpublished, possibly client) footage to someone else's servers and often paying per minute for the privilege.

`youtube-ready-ai` does the core job **on your own machine**: nothing is uploaded anywhere, there's no API key to configure and no per-minute bill. Speech-to-text runs locally via [faster-whisper](https://github.com/SYSTRAN/faster-whisper); titles, descriptions, chapters, and hashtags are drafted by a local LLM you already have running (via [Ollama](https://ollama.com/) or Apple's [MLX](https://github.com/ml-explore/mlx-lm)). Thumbnail frame extraction and thumbnail AI only run when you ask for thumbnail plans. If you don't have a local LLM running, every step still produces a usable (if simpler) result instead of failing — see [Local AI runtimes](#local-ai-runtimes) below.

It's derived from `roughcut-ai` and works as a standalone CLI or a local web app; both leave your source video untouched.

## Quickstart

```bash
git clone <this repo> && cd youtube-ready
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,web,thumbnails,mlx]"

youtube-ready /path/to/your/video.mp4
```

That's it — no accounts, no API keys. The first run downloads a small local Whisper model automatically. Everything lands in a new timestamped folder (see [Output](#output) below). For noticeably better titles/chapters/hashtags, also install a local LLM runtime — see [Local AI runtimes](#local-ai-runtimes) — but it's optional; the command works without one.

## Output

Each core run creates a new timestamped folder containing:

- `transcript.txt` — the complete plain-text transcript
- `transcript.json` — timestamped transcript data
- `captions.srt` — plain UTF-8 SubRip captions ready to upload to YouTube
- `captions.vtt` — WebVTT captions
- `chapters.txt` — validated YouTube chapter lines
- `description.txt` — description with hashtags and chapters appended
- `titles.txt` — suggested titles and reasons
- `hashtags.txt` — suggested hashtags (also appended to `description.txt`)
- `tags.txt` — comma-separated search tags for YouTube Studio's Tags field (kept out of the description, under YouTube's 500-character limit)
- `youtube_metadata.json` — structured metadata and generation details
- `youtube_package.md` — one copy/paste-friendly publishing document

Thumbnail files are created only when you explicitly generate thumbnails:

- `thumbnails/` — candidate frames pulled from the video
- `thumbnail_ideas.txt` / `.json` — 3 thumbnail concepts, each with overlay text, a visual description, a suggested frame, and an image-generation prompt
- `thumbnail_variants.json` — the editable thumbnail assistant plan and rendered variant metadata

## Requirements

- Python 3.11+
- [FFmpeg](https://ffmpeg.org/) on your `PATH` — used for media decoding and manual thumbnail frame extraction (`brew install ffmpeg`, `apt install ffmpeg`, or download a build for Windows)
- Optional, for AI-written titles/chapters/hashtags instead of simpler heuristic ones: [Ollama](https://ollama.com/) plus a local model (`ollama pull qwen2.5:7b-instruct`) — see [Local AI runtimes](#local-ai-runtimes)

No paid API or cloud upload is used, ever. If no local LLM is running, the command still completes using deterministic local fallbacks — see [Local AI runtimes](#local-ai-runtimes).

## Command-line options

```bash
youtube-ready video.mp4 --quality accurate
youtube-ready video.mp4 --language en --context "A review of a new guitar pedal"
youtube-ready video.mp4 --metadata-model qwen2.5:7b-instruct
youtube-ready video.mp4 --no-ai
youtube-ready video.mp4 --thumbnails --thumbnail-style bold
youtube-ready video.mp4 --output-root ./youtube-output
```

### Thumbnails and hashtags

Thumbnails are a manual add-on to the transcription/metadata workflow. In the web app, open the Thumbnail tab after the publishing pack is ready and click **Generate thumbnail plans**. In the CLI, pass `--thumbnails`.

When triggered, `youtube-ready` samples scene changes and moments across the video, then proposes 3 thumbnail concepts. With OpenCV installed, selection considers sharpness, text space and presenter expressions, preferring two visible eyes and a detected smile among relevant presenter shots. It also searches short bursts around up to four promising presenter frames for a stronger take. These are approximate visual signals, not verified eye contact, and add some local processing time. Without OpenCV, sampled frames and transcript-based planning remain available. Fallback concepts choose frames by transcript relevance; AI planning asks for distinct subject, curiosity and outcome concepts with a clear visual hierarchy. No method guarantees viral performance.

Install the optional frame-scoring dependencies with:

```bash
pip install -e ".[thumbnails]"
```

The Thumbnail Studio now renders saved compositions with separate presenter, product, evidence and text regions. Start with three pictures for one title, or keep separate title/thumbnail packages. Product and comparison layouts become available when their source images are supplied and labelled; comparisons also require a comparison title. Layouts never create missing products or results.

For an existing project, **New ideas & options → Get fresh ideas from the video** extracts a fresh candidate set, requests new plans for the selected title and renders all three options. It keeps uploaded assets and archives the previous plan/renders under `thumbnails/versions/`; newly extracted frames use a separate directory. **Rearrange the existing ideas** is the faster alternative: it reuses existing copy and relevant frame candidates. Rebuilding from the text-free photo option no longer clears every headline. The headline layout fills its image area, and falls back to a full photograph if its copy is intentionally removed.

The editor keeps a large preview beside four tool tabs: **Picture** chooses a frame and manages your photos; **Text** edits the headline and optional video title; **Style** offers visual layout choices and **Fine-tune this look** controls; **Finish** gathers real layout issues, feed preview, downloads, AI feedback, history and optional publishing/test notes. Edits keep you in the same tab and preserve open controls. Long operations show progress and temporarily disable other editing actions. Explicit text-placement edits are preserved; automatic placements avoid detected faces, image layers and the duration-badge area. Versions are stored locally and can be restored. Removing an image removes its layers from all options, and unavailable source images are reported.

**Style → Match a look (optional) → Upload an example** samples its colours. With a configured local vision model it also estimates layout and typography, applying only layouts supported by your assets. References supply no factual content and are excluded from source-image assessments. **Preview in a feed** offers Home, Search, Suggested, mobile and light/dark contexts using your own options and uploaded references. The 320px and 168px previews and design checks help inspect legibility, clipping and composition; they do not predict clicks.

Choose **Style → Cutout + blur** for a sharp foreground, softer/darker background, white outlines and uppercase copy on stacked black panels. The preset exposes blur radius, background brightness, outline thickness and outline colour. With product/presenter images it composes separate cutouts; with video alone it keeps the detected foreground in its original position. It is included among the automatic concept candidates.

Cutouts preserve supplied PNG transparency first, then use explicitly configured local U2Net weights, macOS on-device person segmentation (for detected presenters), or approximate OpenCV foreground separation. The macOS backend requires macOS 12+ and installed Swift command-line tools; it compiles a small local helper once into the system temporary cache and does not install tools or download model weights. Person masks may omit held objects, so supply separate product images for product-led compositions. Results and their preparation method are cached under the output pack's `thumbnails/cutouts/` directory. When no usable mask is found, the renderer keeps a photo card; background-only blur keeps the intact sharp photograph if masking fails. Check cutout edges before publishing. No media or references are uploaded.

For optional U2Net cutouts, install `pip install -e ".[cutouts]"` on a supported Python version and set `YOUTUBE_READY_CUTOUT_MODEL` to an existing local U2Net/U2NetP-compatible ONNX model file. The app uses rembg's custom-model session and does not download model weights. Missing dependencies, missing weights or inference failure fall back to OpenCV or the photo. This optional backend needs its own real-model validation on your machine; the default path requires no new model.

**Download all 3** includes full-size images, small previews, a contact sheet and `experiment.json` with titles and visual hypotheses. Run the actual A/B test in YouTube Studio, then use **Finish → Publishing & test notes → Record a test result** to save winner, performed-same or inconclusive outcomes locally. Editing one title switches a fixed-title experiment back to paired mode.

Everything works without it — frame selection just falls back to evenly-spaced timestamps instead of picking the sharpest, most face-forward candidates. Hashtags are generated the same way as titles/chapters: derived from the transcript by the local model (with a heuristic keyword fallback), never from live trend data — there's no internet search involved, since that would break this tool's local-first, no-cloud-calls design.

### Local AI runtimes

Chapters and metadata can be generated by either [Ollama](https://ollama.com/) (default) or [MLX](https://github.com/ml-explore/mlx-lm), which runs a Hugging Face model directly in-process using Apple's MLX framework — no separate server to run, and typically faster on Apple Silicon than Ollama:

```bash
pip install -e ".[mlx]"   # Apple Silicon only
youtube-ready video.mp4 --metadata-backend mlx --metadata-model mlx-community/Qwen2.5-7B-Instruct-4bit
```

The web interface queries each backend for the models you already have and lists them in a real dropdown: Ollama's locally pulled models via `ollama list`, and for MLX, whatever is in your Hugging Face cache (`~/.cache/huggingface/hub`) — download one with `huggingface-cli download <repo-id>` and it'll show up.

Plain text models (Qwen2.5, Llama, etc.) load via `mlx-lm`. Vision-language architectures — Gemma-style and Qwen-VL models included — use [`mlx-vlm`](https://github.com/Blaizzy/mlx-vlm). The quick-start installs both on Apple Silicon.

**Recommended model:** `qwen2.5:7b-instruct` (Ollama) / `mlx-community/Qwen2.5-7B-Instruct-4bit` (MLX). Qwen2.5's instruct line follows structured-JSON instructions reliably and has a long context window for full transcripts, which matters more here than raw model size — a vision-language model (e.g. `qwen2.5vl`, or Gemma 3n) is unnecessary since only the transcript text is used, never the video itself. If you have the RAM for it, `qwen2.5:14b-instruct` (or `mlx-community/Qwen2.5-14B-Instruct-4bit`) gives noticeably better chapter/title quality.

Quality presets use `tiny`, `small`, and `medium` Whisper models for `fast`, `balanced`, and `accurate`. The first run may download the selected Whisper model; transcription then runs locally.

## Web interface

A local browser UI is included for drag-and-drop uploads, live progress, and a tabbed results viewer.

### Quick start (one click)

- **macOS:** double-click `start.command`
- **Windows:** double-click `start.bat`
- **Linux:** run `./start.sh`

The first run creates a virtual environment and installs dependencies automatically; every run after that starts instantly and opens the UI in your default browser.

### Manual start

```bash
pip install -e ".[dev,web,thumbnails,mlx]"
youtube-ready-web
```

This starts a local server (default `http://127.0.0.1:8787`) and opens it in your default browser. Everything still runs locally — the video is processed on your machine and never leaves it. Options:

```bash
youtube-ready-web --port 9000
youtube-ready-web --output-root ./youtube-output --no-open-browser
```

### Previous sessions

Every run's output folder stays on disk, so the web UI lists past sessions (title, date) above the upload form for whichever output folder is currently selected. **Reopen** loads a past run straight back into the results view — transcript, captions, description, hashtags, and any thumbnails you generated — without re-processing the video. **Delete** permanently removes that run's folder. Nothing is deleted automatically; old sessions accumulate until you clean them up.

### Thumbnail Studio

Open a finished run and choose **Thumbnail Studio** for a full-window image editor:

- **Three options to start from.** Each uses a different proven format (Big statement, Time later, Banner statement, Versus, Product diagonal hero, and more), picked from what your video actually says. **Layout** shows every template rendered with your own picture and headline.
- **Tools on the left:** Move `V`, Text `T`, Crop `C`, Cutout `W`, Shapes `U` (arrow, circle, box, underline), Remix `R` (swap layout, another frame, another headline) and Hand `H`. Press `?` for every shortcut.
- **Edit on the canvas:** drag, resize (Shift keeps the shape, Alt resizes from the centre), rotate, snap to guides, double-click the headline to type. A floating toolbar above the selection has the most common actions.
- **Layers** with thumbnails, show/hide, lock, drag-to-reorder and rename. Every image layer has the same Appearance tools: outline (shared colour and thickness), shadow, glow (its own colour), opacity and rotation.
- **Cutouts** are layers. On macOS the cutout keeps the person *and* what they're holding; refine any mask with the brush.
- **Pick a better moment:** under *Picture & nearby frames*, **Scan ±2 seconds** shows every frame around your pick; **Auto-pick best take** chooses one for you.
- **Background library:** add images or save a scene once (stored in `~/.youtube_ready/backgrounds`), then use them behind your cutout in any video.
- **Match a look:** upload a thumbnail you like and the studio copies its colours and, where it can, its layout and lettering.
- **Checks with one-click fixes:** text size and fit, headline repeating the title, too many competing images, and anything under YouTube's video-length badge (the dashed **Safe zones** box marks that corner; it is only a guide and never changes the image).
- **Undo/redo** (⌘Z / ⇧⌘Z), a named **History** list, and hold `\` to compare with the original picture.

Headlines use bundled Google Fonts (Anton by default) so renders look the same on every computer; add your own `.ttf`/`.otf` from the text panel. Thumbnail checks are layout and readability checks — they do not predict clicks; use YouTube Studio's *Test & compare* for that.

### Titles

Titles are built from facts the video states — product names, prices, how long you've used something, specs, comparisons, verdicts and questions — then scored against YouTube's guidance (most important words first, specific, accurate, no clickbait) and chosen per viewer motivation: one search-led, one browse-led and one outcome-led title. More ranked options are listed in `titles.txt`.

## YouTube notes

The generated chapters are validated to begin at `00:00`, contain at least three entries, remain in ascending order, and keep every chapter at least 10 seconds long. Videos shorter than 30 seconds cannot satisfy all of those constraints, so the project emits no chapter list and records the reason in `youtube_metadata.json`.

You should review names, specialist terminology, and proper nouns before publishing; speech recognition and generative metadata can make mistakes.

## Test

```bash
pytest
```

The optional DOM interaction test covers the thumbnail tabs, autosave, layout selection, saved editing context, warning severity and crop controls. It uses a temporary test dependency and adds no frontend build step:

```bash
npm install --prefix /tmp/youtube-ready-ux-check --no-save linkedom@0.18.15
NODE_PATH=/tmp/youtube-ready-ux-check/node_modules node tests/test_thumbnail_studio_ui.cjs
```

Style references can guide supported colours, headline bounds, alignment, size,
case and text treatment when a local vision model is available. Without one,
the studio explicitly reports a colour-only match. Reference text placement is
kept during rendering rather than silently moved to avoid subjects; inspect the
preview for overlaps. Matching uses the available renderer rather than copying
an exact font or recreating the reference's people, products or claims.

For cutout and blurred-background layouts, open **Picture → Fix cutout edges →
Refine cutout**. Use Restore to paint missing original photo pixels back in, or
Erase to remove leftover background. Adjust the brush size, use Undo for a
stroke, and press Save cutout to update the thumbnail. Corrections and history
are stored locally; original images are unchanged.

Cutouts are optional for every look: use the main-photo or image-layer cutout
checkboxes in **Picture**. The cutout editor supports **100–600% zoom** with
scrolling and a Fit button. **Feather** ranges from 0% (hard edge) to 100%
(soft falloff across the brush). Feather affects new brush marks, including
Restore and Erase; saved masks retain the softened edges.

**Picture → Adjust the picture** provides separate background and foreground
adjustments: brightness, contrast, saturation, warmth, green–magenta tint,
sharpness and a colour wash with adjustable strength. Individual image layers
also have their own controls. Reset buttons restore each group independently.
Choose Solid colour, Original photo, or Original photo, blurred behind cutouts;
blur amount is adjustable. Adjustments preserve mask transparency and original
source files, and do not change headline or outline colours. Sliders update the
rendered preview on release, including during the initial draft stage.

Scene treatment preserves the thumbnail theme. For a sidebar or other layered
layout, the scene background and cutout share the same source crop, fit, size
and position within their image area. Blur and background colour adjustments
operate there, leaving the sidebar canvas and headline layout intact. Cutout
masks no longer trigger automatic trimming or rescaling of the subject.
