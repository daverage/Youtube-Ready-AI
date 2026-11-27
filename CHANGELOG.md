# Changelog

## 0.2.0

A rebuilt Thumbnail Studio, research-driven templates, and better titles. Everything still runs locally.

### Thumbnail Studio — a real image editor
- Full-window dark workspace: top bar (options, New ideas, Compare, History, shortcuts, Download), left **tool rail** (Move V, Text T, Crop C, Cutout W, Shapes U, Remix R, Hand H), canvas, and a right panel with **Layers** + the selection's properties.
- Direct manipulation: eight resize handles (Shift keeps aspect, Alt from centre), rotation handle, snapping with guides, arrow-key nudging, on-canvas headline editing, floating toolbar above the selection.
- Layers panel with thumbnails, show/hide, lock, drag-to-reorder and rename.
- Undo/redo (⌘Z / ⇧⌘Z) with a named **History** list; hold `\` to compare with the original picture; `?` shortcut sheet.
- One cutout model: every cutout is a layer with the same outline (shared colour/thickness), shadow, **glow (own colour)**, opacity and rotation; one place to cut out (the Cutout tool).
- Smarter macOS cutouts: person segmentation combined with the foreground-object mask so held objects (guitars, pedals) stay in.
- **Scan ±2 seconds** around the chosen frame and pick a better moment, plus auto-pick best take.
- **Background library**: save scenes or add your own images once and reuse them behind the cutout in any video (stored in `~/.youtube_ready/backgrounds`).
- Template gallery shows real previews with your picture and headline; Compare all 3; mock feed preview; Arrow/Circle/Box/Underline elements.
- Layout checks with one-click fixes (text size/fit, headline repeats title, competing images, pixel-accurate timestamp-badge check with "Move clear"); auto-placement keeps the headline full size and in frame.

### Templates and typography
- Bundled Google Fonts (Anton default, Bebas Neue, Archivo Black, Poppins Black, Passion One, Bangers, Luckiest Guy) so renders match on every machine; add your own fonts from the text panel.
- Headline styles: colour blocks, tilt, small set-up / big punchline, gradient highlight words, drop shadow, underline swoosh.
- Format-driven templates from thumbnail research: Big statement, Time later, Banner statement, Versus (with VS badge), Product diagonal hero; the three options now use different formats.

### Titles
- New evidence-led title generator: extracts concrete facts from the transcript (names, prices, periods of use, specs, comparisons, verdicts, questions), gathers candidates from a dedicated model pass and fact templates, scores them against YouTube's guidance and picks the best distinct search / browse / outcome title. Alternatives are listed in `titles.txt`. Works without a model.

### Fixes
- "Layer identifiers must be unique" when hiding/showing layers.
- Stale layer data could silently undo the previous edit after quick successive edits.
- Overlays, menus and progress toasts no longer cover the toolbar; the canvas fits any window size.
- Price detection no longer swallows trailing punctuation.
- An unreadable library background no longer fails the render; it falls back and explains.
- Uploaded images keep only image file extensions, so an upload can never be served back as a web page.
- Uploading to a job that is still processing returns "unknown job" instead of a server error.
- The title picker never chooses a title whose wording the video doesn't support while grounded alternatives exist.
- Outline style now lives in one place (the layer's Appearance section).
