# youtube-ready-ai

Turn one local video file into a complete YouTube publishing pack — transcript, captions, chapters, title options, description, and hashtags — with a single command or a drag-and-drop web UI. Thumbnail planning is available as an explicit follow-up step.

## Why this exists

Publishing a video to YouTube properly means writing a transcript, captions, chapter markers, a description, a title that isn't clickbait-but-still-gets-clicked, some hashtags, and a thumbnail — every time, for every video. Doing that by hand is slow. Doing it with a cloud AI service means uploading your (possibly unpublished, possibly client) footage to someone else's servers and often paying per minute for the privilege.

`youtube-ready-ai` does the core job **on your own machine**: nothing is uploaded anywhere, there's no API key to configure and no per-minute bill. Speech-to-text runs locally via [faster-whisper](https://github.com/SYSTRAN/faster-whisper), or [mlx-whisper](https://github.com/ml-explore/mlx-examples) on Apple Silicon. Titles, descriptions, chapters and hashtags are drafted by a local LLM via [Ollama](https://ollama.com/) or Apple's [MLX](https://github.com/ml-explore/mlx-lm). The installer sets that up for you. Thumbnail frame extraction and thumbnail AI only run when you ask for thumbnail plans. If you don't have a local LLM running, every step still produces a usable (if simpler) result instead of failing — see [Local AI runtimes](#local-ai-runtimes) below.

It's derived from `roughcut-ai` and works as a standalone CLI or a local web app; both leave your source video untouched.

![The home screen: drop a video, previous sessions on the right, AI status in the header](docs/screenshots/01-home.png)

*Screenshots in this README are real runs on an 18-minute guitar review (the Enya Inspire Pro AL) on an M-series Mac with Gemma 4 12B.*

## Quickstart

### 1. Install everything (once)

| | Double-click | or in a terminal |
|---|---|---|
| **macOS** | `install.command` | `./install.sh` |
| **Windows** | `install.bat` | `start.bat install` |
| **Linux** | | `./install.sh` |

The installer does the whole job:
- **Python.** It finds Python 3.11+, or installs it with Homebrew on macOS or winget on Windows.
- **The app.** It creates a private `.venv` and installs the app into it, so it never touches your system Python or your PATH.
- **AI runtime.** It installs [Ollama](https://ollama.com/download): Homebrew or a direct app download on macOS, winget on Windows, the official script on Linux.
- **AI model.** It downloads the model that suits your computer (see [Local AI runtimes](#local-ai-runtimes)).

Every AI step asks first and is optional. Without AI the app still produces a complete pack using built-in rules.

### 2. Run it

Double-click `start.command` (macOS) or `start.bat` (Windows), or run `./start.sh`. The app opens in your browser. The **Setup** chip in the top-right shows what's installed and can install or download anything missing in one click.

![Setup: one checklist for transcription, FFmpeg, the AI runtime and the model](docs/screenshots/02-setup.png)

### From a terminal

```bash
python3 -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[web,thumbnails]"                       # Apple Silicon: ".[web,thumbnails,mlx]"
python -m youtube_ready setup                            # checks this computer, installs Ollama + model
python -m youtube_ready /path/to/your/video.mp4          # CLI
python -m youtube_ready web                              # web app
```

`python -m youtube_ready …` works even when pip's script folder isn't on your PATH. Inside an activated `.venv`, the `youtube-ready`, `youtube-ready-web` and `youtube-ready-setup` commands work as well. If pip says *"installed in '…/Library/Python/3.11/bin' which is not on PATH"*, you installed outside a virtual environment. Use the installer above, or call `python3 -m youtube_ready setup` instead.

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

- Python 3.11+ on Windows, macOS or Linux
- FFmpeg is bundled (via `imageio-ffmpeg`); an `ffmpeg` already on your `PATH` is used in preference
- Optional, for AI-written titles, chapters, descriptions and thumbnail checks: [Ollama](https://ollama.com/download). Run `python -m youtube_ready setup` (or use the web app's **Setup** chip) to install it and download the right model, described under [Local AI runtimes](#local-ai-runtimes)
- Linux only: minimal installs may need OpenCV's system libraries (`sudo apt install libgl1 libglib2.0-0`)

No paid API or cloud upload is used. If no local model is available, the command still finishes using deterministic local fallbacks.

## Command-line options

```bash
youtube-ready video.mp4 --quality accurate
youtube-ready video.mp4 --language en --context "A review of a new guitar pedal"
youtube-ready video.mp4 --metadata-model gemma4:12b-mlx   # default is 'auto'
youtube-ready video.mp4 --no-ai
youtube-ready video.mp4 --thumbnails --thumbnail-style bold
youtube-ready video.mp4 --output-root ./youtube-output
```

### Thumbnails and hashtags

Thumbnails are a manual add-on to the transcription/metadata workflow. In the web app, choose **Create thumbnail** after the publishing pack is ready and click **Create 3 thumbnail ideas**. In the CLI, pass `--thumbnails`.

When triggered, `youtube-ready` samples scene changes and moments across the video, then proposes 3 thumbnail concepts. With OpenCV installed, selection considers sharpness, text space and presenter expressions, preferring two visible eyes and a detected smile among relevant presenter shots. It also searches short bursts around up to four promising presenter frames for a stronger take. These are approximate visual signals, not verified eye contact, and add some local processing time. Without OpenCV, sampled frames and transcript-based planning remain available. Fallback concepts choose frames by transcript relevance; AI planning asks for distinct subject, curiosity and outcome concepts with a clear visual hierarchy. No method guarantees viral performance.

Install the optional frame-scoring dependencies with:

```bash
pip install -e ".[thumbnails]"
```

The Thumbnail Studio now renders saved compositions with separate presenter, product, evidence and text regions. Start with three pictures for one title, or keep separate title/thumbnail packages. Product and comparison layouts become available when their source images are supplied and labelled; comparisons also require a comparison title. Layouts never create missing products or results.

For an existing project, **New ideas & options → Get fresh ideas from the video** extracts a fresh candidate set, requests new plans for the selected title and renders all three options. It keeps uploaded assets and archives the previous plan/renders under `thumbnails/versions/`; newly extracted frames use a separate directory. **Rearrange the existing ideas** is the faster alternative: it reuses existing copy and relevant frame candidates. Rebuilding from the text-free photo option no longer clears every headline. The headline layout fills its image area, and falls back to a full photograph if its copy is intentionally removed.

The inspector has three tabs: **Edit** (layers and the selected item's settings), **Layout** (every template rendered with your picture) and **Check** (layout issues, feed preview, AI feedback, history and publishing/test notes). Edits keep you in the same tab and preserve open controls. Long operations show progress and temporarily disable other editing actions. Explicit text-placement edits are preserved; automatic placements avoid detected faces, image layers and the duration-badge area. Versions are stored locally and can be restored. Removing an image removes its layers from all options, and unavailable source images are reported.

**Match a look → Upload an example** samples its colours. With a configured local vision model it also estimates layout and typography, applying only layouts supported by your assets. References supply no factual content and are excluded from source-image assessments. **Preview in a feed** offers Home, Search, Suggested, mobile and light/dark contexts using your own options and uploaded references. The 320px and 168px previews and design checks help inspect legibility, clipping and composition; they do not predict clicks.

Choose the **Cutout + blur** layout for a sharp foreground, softer/darker background, white outlines and uppercase copy on stacked black panels. The preset exposes blur radius, background brightness, outline thickness and outline colour. With product/presenter images it composes separate cutouts; with video alone it keeps the detected foreground in its original position. It is included among the automatic concept candidates.

Cutouts preserve supplied PNG transparency first, then use explicitly configured local U2Net weights, macOS on-device person segmentation (for detected presenters), or approximate OpenCV foreground separation. The macOS backend requires macOS 12+ and installed Swift command-line tools; it compiles a small local helper once into the system temporary cache and does not install tools or download model weights. Person masks may omit held objects, so supply separate product images for product-led compositions. Results and their preparation method are cached under the output pack's `thumbnails/cutouts/` directory. When no usable mask is found, the renderer keeps a photo card; background-only blur keeps the intact sharp photograph if masking fails. Check cutout edges before publishing. No media or references are uploaded.

For optional U2Net cutouts, install `pip install -e ".[cutouts]"` on a supported Python version and set `YOUTUBE_READY_CUTOUT_MODEL` to an existing local U2Net/U2NetP-compatible ONNX model file. The app uses rembg's custom-model session and does not download model weights. Missing dependencies, missing weights or inference failure fall back to OpenCV or the photo. This optional backend needs its own real-model validation on your machine; the default path requires no new model.

**Download all 3** includes full-size images, small previews, a contact sheet and `experiment.json` with titles and visual hypotheses. Run the actual A/B test in YouTube Studio, then use **Check → Publishing & test notes → Record a test result** to save winner, performed-same or inconclusive outcomes locally. Editing one title switches a fixed-title experiment back to paired mode.

Everything works without it — frame selection just falls back to evenly-spaced timestamps instead of picking the sharpest, most face-forward candidates. Hashtags are generated the same way as titles/chapters: derived from the transcript by the local model (with a heuristic keyword fallback), never from live trend data — there's no internet search involved, since that would break this tool's local-first, no-cloud-calls design.

### Local AI runtimes

By default (`--metadata-model auto`) the app chooses a model for your hardware. It uses the recommended build if it is installed, otherwise the largest installed Gemma 4 that fits, otherwise any installed model, otherwise the built-in rules. `python -m youtube_ready setup` and the web app's Setup chip show the recommendation and can download it.

Gemma 4 is the default family because one model covers both jobs: text (titles, chapters, descriptions) and vision (thumbnail checks, labelling uploaded images). The build format is chosen per machine:

| Machine | Recommended | Ollama tag | MLX backend repo |
|---|---|---|---|
| Apple Silicon, 8–15 GB | Gemma 4 E4B | `gemma4:e4b-mlx` | `mlx-community/gemma-4-E4B-it-qat-4bit` |
| Apple Silicon, 16–31 GB | **Gemma 4 12B** | `gemma4:12b-mlx` | `mlx-community/gemma-4-12B-it-qat-4bit` |
| Apple Silicon, 32–63 GB | Gemma 4 26B-A4B (MoE) | `gemma4:26b-mlx` | `mlx-community/gemma-4-26B-A4B-it-qat-4bit` |
| Apple Silicon, 64 GB+ | Gemma 4 31B | `gemma4:31b-mlx` | `mlx-community/gemma-4-31B-it-qat-4bit` |
| NVIDIA, under 10 GB VRAM | Gemma 4 E4B | `gemma4:e4b-it-qat` | |
| NVIDIA, 10–19 GB | **Gemma 4 12B** | `gemma4:12b-it-qat` | |
| NVIDIA, 20–27 GB | Gemma 4 26B-A4B | `gemma4:26b-a4b-it-qat` | |
| NVIDIA, 28 GB+ | Gemma 4 31B | `gemma4:31b-it-qat` | |
| CPU only, under 20 GB RAM | Gemma 4 E4B | `gemma4:e4b-it-qat` | |
| CPU only, 20–31 GB | Gemma 4 12B | `gemma4:12b-it-qat` | |
| CPU only, 32 GB+ | Gemma 4 26B-A4B | `gemma4:26b-a4b-it-qat` | |

- **On a Mac, use the MLX builds.** They run on the GPU through Metal and use unified memory directly, so they are faster than the GGUF builds there. Ollama's `-mlx` tags give you this without the extra Python packages.
- **On NVIDIA and CPU, use the QAT builds.** Google trained them with quantisation in mind, so they keep close to full quality at 4-bit size.
- **On CPU-only machines with 32 GB+, use the 26B mixture-of-experts model.** It runs only about 4B parameters per token, so it beats the dense 12B on both quality and speed there.
- **Any other model works too.** Pick it in the dropdown or pass `--metadata-model`. Qwen3.6 (`qwen3.6:35b-a3b`) is a strong text-only alternative on 32 GB+ machines, but it can't do the thumbnail vision checks.

How the app talks to Ollama:
- It sizes the context window to each request, because Ollama's small default window would otherwise drop the start of long transcripts.
- It sends the expected JSON schema, so the reply always matches the structure.
- It turns off "thinking" mode and keeps the model loaded between the calls in one run.

The in-process MLX backend is still available (`pip install -e ".[mlx]"`, then `--metadata-backend mlx --metadata-model mlx-community/gemma-4-12B-it-qat-4bit`). Text models load via `mlx-lm`, and vision-language models (Gemma, Qwen-VL) via `mlx-vlm`.

**Transcription** picks its engine automatically:
- **Apple Silicon with the `mlx` extra:** `mlx-whisper` on the GPU.
- **NVIDIA:** `faster-whisper` on CUDA in float16.
- **Otherwise:** `faster-whisper` on the CPU in int8.

The quality presets `fast`, `balanced` and `accurate` use the Whisper `tiny`, `small` and `medium` models. With a GPU, `accurate` uses `large-v3-turbo` instead, which is more accurate and still quick. If the GPU engine fails, the app falls back to the CPU instead of stopping.

## Web interface

A local browser UI for drag-and-drop uploads, live progress, a copy-ready YouTube package and the Thumbnail Studio. Start it with `start.command` / `start.bat` / `./start.sh`, or `python -m youtube_ready web` (options: `--port 9000`, `--output-root ./youtube-output`, `--no-open-browser`). It serves `http://127.0.0.1:8787` and opens it in your browser. Everything runs locally.

The form only asks for what matters: transcription quality, spoken language (optional), and one line on what the video is about (optional; it helps titles). The AI runtime, model and output folder sit under **Advanced options**. Leave the model on **Auto** to use the best installed model for your computer.

![Progress: each step reported live, transcription on the Apple Silicon GPU](docs/screenshots/03-progress.png)

### Your YouTube package

When a run finishes, the steps along the top take you through **Review content**, **Create thumbnail**, **Review package** and **Export**:
- **Review content** plays the video with editable subtitles. Corrections you add under *Custom spellings & words* (for example `enia → Enya`) apply to every future transcription.
- **Review package** shows everything you paste into YouTube Studio as copy-ready cards:
  - three titles, one each for search, browse and outcome
  - the description, with hashtags and chapters appended
  - chapters
  - hashtags and tags

![Review content: the video with its subtitles, every line editable](docs/screenshots/04-review.png)

![The YouTube package: titles, description, chapters, hashtags and tags, each with a Copy button](docs/screenshots/05-package.png)

### Previous sessions

Every run's output folder stays on disk, so the web UI lists past sessions (title, date) above the upload form for whichever output folder is currently selected. **Reopen** loads a past run straight back into the results view — transcript, captions, description, hashtags, and any thumbnails you generated — without re-processing the video. **Delete** permanently removes that run's folder. Nothing is deleted automatically; old sessions accumulate until you clean them up.

### Thumbnail Studio

Open a finished run and choose **Create thumbnail** for a full-window image editor:

![Thumbnail Studio with one of three generated options, the layer list and the inspector](docs/screenshots/06-studio.png)

![A layer selected: drop shadow and glow with their full settings](docs/screenshots/07-studio-effects.png)

![Compare all 3: the generated thumbnails side by side at full and feed size](docs/screenshots/08-compare.png)

- **Three options to start from.** Each uses a different proven format (Big statement, Time later, Banner statement, Versus, Product diagonal hero, and more), picked from what your video actually says. **Layout** shows every template rendered with your own picture and headline.
- **Tools on the left:** Move `V`, Text `T`, Crop `C`, Cutout `W`, Shapes `U` (arrow, circle, box, underline), Remix `R` (swap layout, another frame, another headline) and Hand `H`. Press `?` for every shortcut.
- **Edit on the canvas:** drag, resize (Shift keeps the shape, Alt resizes from the centre), rotate, snap to guides, double-click the headline to type. A floating toolbar above the selection has the most common actions.
- **Layers** with thumbnails, show/hide, lock, drag-to-reorder and rename.
- **A tidy inspector.** The right-hand panel uses the same collapsible groups everywhere, most-used first:
  - **Image layer:** Effects → Transform → Colour & light → Source & crop.
  - **Headline:** Text → Style → Colours → Size & position → Effects.
- **Full shadow and glow controls.** Each effect's settings appear under its switch when it's turned on:
  - **Drop shadow:** colour, opacity, softness, distance and angle.
  - **Glow:** colour, size and strength.
  - Both work on image layers and on the headline. Outline has colour and thickness.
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

For cutout and blurred-background layouts, select the layer and choose
**Refine cutout…** (or press `W` for the Cutout tool). Use Restore to paint missing original photo pixels back in, or
Erase to remove leftover background. Adjust the brush size, use Undo for a
stroke, and press Save cutout to update the thumbnail. Corrections and history
are stored locally; original images are unchanged.

Cutouts are optional for every look: cut out any image layer from the Cutout tool. The cutout editor supports **100–600% zoom** with
scrolling and a Fit button. **Feather** ranges from 0% (hard edge) to 100%
(soft falloff across the brush). Feather affects new brush marks, including
Restore and Erase; saved masks retain the softened edges.

Selecting the **Background** layer (*Adjust the picture*) provides separate background and foreground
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
