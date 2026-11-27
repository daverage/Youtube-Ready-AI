# Thumbnail creation research and proposed direction

Research date: 25 November 2026. Scope: first-party creator accounts, YouTube guidance, vidIQ product documentation, and local implementation feasibility. This is a research and design proposal, not a claim that the proposed workflow has improved click-through rate.

## Recommendation

Build a small thumbnail studio around **promise → visual concept → suitable assets → composition → preview → experiment**. Better frame selection helps, but cannot by itself produce the deliberate layouts made by professional thumbnail designers. Replicate the observable workflow and editing capabilities; vidIQ's internal generation and ranking implementation is not specified by the public documentation reviewed here.

The most valuable next work is a renderer that actually executes a composition plan: isolated subjects, multiple independently positioned layers, protected faces/products, and intentional text placement. Prompt improvements alone cannot supply these capabilities.

## What the primary sources establish

### Successful creators use deliberate production and revision

Jon Youshaei's firsthand account of visiting MrBeast's thumbnail studio documents storyboards for concept selection, stand-ins for positioning, and floor gridlines for repeatable lighting and shadows. The original interview includes a thumbnail-studio segment starting at 00:00. This supports planned image production rather than a universal recipe for facial expressions. [Youshaei's studio visit](https://www.linkedin.com/posts/youshaei_when-mrbeast-said-we-could-film-our-interview-activity-7201751342388842497-82-h), [MrBeast interview](https://www.youtube.com/watch?v=IXEewFEDieU).

MKBHD's own Studio channel published a review with Marques and graphic designer Tim McMahon, explicitly covering photo editing and the designer's thumbnails. This is direct evidence of a bespoke photographic/design workflow; the page description alone does not establish a particular layout rule or a measurable performance advantage. [Reviewing Old MKBHD Thumbnails](https://www.youtube.com/watch?v=C30pZf2d1jE).

Veritasium published its own discussion of title/thumbnail packaging and success. Its description establishes the importance the creator places on packaging; detailed causal claims or percentage improvements require inspecting the actual experiments, not inferring them from the video's success. [Clickbait is Unreasonably Effective](https://www.youtube.com/watch?v=S2xHZPH5Sng).

Colin & Samir's public curriculum starts with defining the audience, then developing intriguing titles/thumbnails, then delivering the thumbnail's promise through the opening. Their public framework page names transformation, social proof and compelling visuals as examples. The full sixteen-framework guide is email-gated and was not accessed; this report does not claim to reproduce it. [Public Playbook curriculum](https://www.colinandsamir.com/playbook), [Public thumbnail framework examples](https://courses.colinandsamir.com/16-thumbnail-frameworks).

YouTube's Creator Insider published a 2024 discussion with MrBeast's packaging lead Chucky Appleby and discovery lead Todd Beaupré. A newer October 2026 interview explicitly includes chapters on matching titles/thumbnails, CTR-only optimization, face-free thumbnails and finding a channel's own style. These chapter headings identify useful questions; they do not prove universal answers. The research deliberately avoids repeating secondary claims about fifty concepts, closed-mouth win rates, or thumbnail budgets without a directly inspectable original transcript. [2024 interview](https://www.youtube.com/watch?v=HP-rqigfw2s), [2026 interview](https://www.youtube.com/watch?v=Au_x7IRClH4), [YouTube's description of the 2024 conversation](https://blog.youtube/creator-and-artist-stories/renes-top-five-on-youtube-march-7-2024-edition/).

**Our inference:** the transferable practice is designing and comparing alternative visual stories, gathering usable photographs, and preserving a recognizable channel style. Automatically adding a face or exaggerated reaction is an insufficient substitute.

### YouTube recommends audience-specific, readable, accurate packaging

YouTube advises creators to consider the intended viewer, avoid excessive complexity, use readable type and composition, and recognize that different audiences prefer different styles. It recommends taking photos during production, studying videos the audience watches, and evaluating thumbnails/titles by audience and traffic source. Searchable and curiosity-led titles serve different discovery situations. Accurate expectations matter because disappointed viewers may stop watching. [YouTube thumbnail and title guidance](https://support.google.com/youtube/answer/12340300?hl=en).

**Our inference:** camera-facing and smiling are useful preferences for an upbeat presenter shot, not hard requirements for every video. Product reviews may need a large product, tutorials may need visible evidence of the result, and a serious topic may need a neutral expression. The user's preferred smile should remain a configurable default among suitable presenter shots.

### vidIQ provides a complete generation/editing loop

The current web Thumbnails help page, updated July 2026, documents starting from video, text, or attached faces/objects/references. It describes one generated result, then editing text, adding/replacing images, stickers, likeness/face swap, Smart Commands, history and download. It acknowledges imperfect prompt adherence and unpredictable positioning. It recommends first defining the single promise, emotion, assets and short complementary copy. [Current vidIQ Thumbnails](https://support.vidiq.com/en/articles/10152120-thumbnails).

The older December 2024 extension builder describes three AI options or one captured-frame option, followed by an editor with text styling, image positioning/opacity and background removal. This is a separate documented surface; it should not be confused with the current web tool's generation count. [vidIQ extension AI Thumbnail Builder](https://support.vidiq.com/en/articles/10099973-ai-thumbnail-builder).

vidIQ's dedicated best-practices page recommends specific instructions for composition, palette and emotion; two or three references with a shared visual style; and clear, well-lit, shoulders-up subject photos. References guide composition and palette rather than content. It recommends refining a specific part instead of replacing the entire result, saving successful prompts, and making large edits sequentially. [vidIQ thumbnail best practices](https://support.vidiq.com/en/articles/13946970-best-practices-getting-the-most-out-of-vidiq-thumbnails).

Its Preview tool shows thumbnail/title combinations in Home, Search, Suggested and Mobile contexts, with surrounding competition, different positions, and light/dark themes. The preview is a visual simulation rather than a prediction of actual recommendation placement. [vidIQ Thumbnail Preview](https://support.vidiq.com/en/articles/9829132-thumbnail-preview).

Optimize provides feedback covering composition, contrast, curiosity, brevity, clarity, facial features, topic match and execution. The reviewed page lists criteria, not a reproducible scoring algorithm, training dataset, or validated CTR prediction formula. [vidIQ Optimize](https://support.vidiq.com/en/articles/8972670-optimize).

**Our inference:** we can emulate brief-driven concepts, reference style profiles, reusable real assets, editable layers, targeted refinement, contextual previews and diagnostic feedback. Exact generative quality and private scoring cannot be promised. Face swapping or fabricating expressions would also go beyond this project's current truthful-source approach; prefer selecting a real expression or accepting a supplied photo.

### Real experiments determine performance

YouTube currently supports up to three titles, thumbnails or paired options in eligible desktop Studio tests. It runs concurrent A/B/C tests and uses watch time rather than CTR alone. It recommends meaningfully different options and explains that insufficient impressions or similar alternatives can produce inconclusive results. Tests may take up to two weeks; no winner is a normal outcome. [YouTube A/B testing documentation](https://support.google.com/youtube/answer/16391400?hl=en).

**Our inference:** export three coherent packages with their hypotheses and record actual Studio results. A local quality checklist should identify concrete design defects, not label an image as viral or display an invented expected CTR.

## Gap between the current builder and that workflow

These implementation observations were verified by the parent review of the working tree on the research date. Line numbers may shift as work continues.

| Current behavior | Consequence | Required capability |
| --- | --- | --- |
| [Automatic crop](src/youtube_ready/render.py:185) depends mainly on style and a crop-instruction keyword. | Detailed plans do not reliably determine the picture. | Explicit normalized subject boxes, layer placements and crop constraints. |
| [Composition treatment](src/youtube_ready/render.py:195) blurs the entire frame. | A request to suppress the background can also soften the presenter/product. | Foreground mask; preserve subject detail while treating only the background. |
| [Supporting asset selection](src/youtube_ready/render.py:214) chooses one matching asset. | A planned presenter-plus-product or two-product comparison cannot be faithfully represented through independent assets. | Multiple layers with explicit asset identifiers, z-order and transforms. |
| [Asset compositing](src/youtube_ready/render.py:279) uses existing alpha transparency; it does not remove opaque backgrounds. | A normal JPEG can appear as a rectangular pasted photograph. | Optional local segmentation or an explicit crop/card treatment when no mask exists. |
| [Text rendering](src/youtube_ready/render.py:90) wraps across the canvas and uses fixed vertical positions. | Text can compete with or cover the important subject. | Reserved text regions, subject collision checks, duration-badge exclusion and minimum mobile text size. |
| [Assistant-field attachment](src/youtube_ready/thumbnails.py:1356) overwrites planned text position from the variant even when preserving existing fields; the [plan model](src/youtube_ready/models.py:219) has descriptive instructions rather than boxes/layers. | A vision-assisted plan can suggest a placement that is discarded, and prose is not an executable layout. | Clear ownership of planned versus user-edited positions, backed by explicit layer geometry. |
| [Render pipeline](src/youtube_ready/render.py:363) applies these fixed operations. | Rich planning prose can overstate what the image renderer actually executes. | An executable composition contract, followed by inspection of the rendered result. |

The recent frame changes improve the raw material: eye/smile evidence, nearby-take search and quality-first duplicate suppression. They do not implement subject isolation, arbitrary layers, or audience testing.

The planner currently hardcodes one variant for each search/browse/outcome title in `generate_thumbnail_variants` and `_variant_prompt`. Add multiple visual alternatives for the **same chosen title**: three paired packages change two variables together, whereas a fixed-title thumbnail experiment can isolate the image change. Offer separate export modes for three thumbnails with one title and three deliberate title/thumbnail pairs. Strategy labels should describe audience intent, not act as mandatory layout families.

## Proposed workflow for this app

The following is our design proposal, not a description of vidIQ internals.

1. **Make a compact packaging brief.** State the audience, one truthful promise, the title's role, what the image adds, source evidence and any forbidden implication. Keep the existing transcript/brief as the factual authority.
2. **Inspect visual assets before choosing a concept.** Build a contact sheet of relevant frames, strong presenter takes, products/results and supplied photos. Use local vision when available to describe actual visible evidence. Keep heuristic confidence separate from a visual inspection.
3. **Generate several inexpensive concepts before rendering.** A practical starting budget is six to nine small structured concepts, then select three for diversity and available assets. This budget is a proposed resource tradeoff, not a creator-proven optimum. Do not force search/browse/outcome labels to imply three different stories when the footage only supports one.
4. **Choose an executable layout.** Initial families: product hero; presenter plus product; evidence/result hero; supported two-item comparison; clean scene with no text. Give each layer a real source, bounds and purpose. Do not select comparison when only one item is supported.
5. **Assemble real source assets.** Prefer clear face/product cutouts with separate backgrounds. Preserve labels, identity and result evidence. If segmentation fails, use a deliberate photo card or intact frame; do not silently pretend a cutout exists.
6. **Place short optional copy last.** Use it to add a missing question, number or verdict. Keep the exact amount/currency and factual qualifiers. Allow zero text where the title and picture already communicate the promise.
7. **Render and critique the output.** Inspect both full size and 320px/160px previews. Check focal hierarchy, subject clipping, legibility, collisions, unsupported additions, and whether the title and image tell the same story. Surface the largest fix and apply it to the existing composition.
8. **Preview and export three packages.** Show a local mock feed with title, duration badge, light/dark and phone sizing. Include a side-by-side contact sheet and a small hypothesis manifest for later Studio testing. These previews do not predict recommendation placement.

## What can stay fully local

| Capability | Feasibility and fallback |
| --- | --- |
| Structured concepts and truthful copy | Existing local text model plus deterministic fallbacks. Explicit evidence and available assets constrain plans. |
| Layered composition, typography and previews | Deterministic Pillow rendering and plain JavaScript UI; no network or generative model required. |
| Background removal | Optional local model. Rembg documents CLI/Python use, CPU execution and model downloads; select an explicitly local backend, plan installation/download, cache models locally, and retain an intact-photo fallback. Do not assume every Python version or device is supported. [Rembg official repository](https://github.com/danielgatis/rembg). |
| Better presenter scoring | Optional MediaPipe Face Landmarker outputs landmarks, expression blendshapes and transformation matrices. These could support head orientation, eye openness and smile scoring. This is a proposed use, not verified gaze estimation or guaranteed accuracy. Retain OpenCV fallback. [MediaPipe Face Landmarker](https://developers.google.com/edge/mediapipe/solutions/vision/face_landmarker?tab=Python). |
| Person-only masking | MediaPipe Image Segmenter documents person/background and person-part models; masks can support background-only effects. General product isolation needs a suitable different model or supplied transparent image. [MediaPipe Image Segmenter](https://developers.google.com/edge/mediapipe/solutions/vision/image_segmenter?tab=Python). |
| Image generation / semantic editing | Possible as a separate optional backend, but quality, memory and model availability require evaluation. It must not become a requirement for existing local workflows or silently upload media. |
| Real performance feedback | Export locally; let the user run YouTube Studio tests and import or enter results. A/B outcome cannot be derived from the thumbnail pixels alone. |

## Implementation order and acceptance criteria

**Priority 1 — make plans real.** Define explicit layers and protected subject/text regions; implement multiple assets, masking with fallback and background-only treatment. Honor planned text placement unless the creator has explicitly overridden it. Acceptance: a presenter/product concept visibly contains both intended assets, with neither blurred nor covered by text; explicit user edits survive rerendering.

**Priority 2 — make alternatives meaningful.** Add asset-aware concept generation and a transparent diversity selection step, including multiple concepts for one fixed title. Acceptance: the three exports differ in a supported visual hypothesis, not merely caption/color; unsupported comparison or result claims are rejected. The export manifest identifies whether the experiment changes thumbnails alone or paired titles and thumbnails.

**Priority 3 — inspect and iterate.** Add small-size/mock-feed preview using the creator's own or uploaded references, saved versions and one-action refinement. Do not automatically scrape competing videos or upload local media. Acceptance: changing text placement does not regenerate or alter the source subjects; the image's rendered defects are distinguished from unverified predictions.

**Priority 4 — learn from evidence.** Export a test manifest and store manual Studio results, including inconclusive outcomes. Use results to inform this channel's preferences without generalizing one test to every niche.

Evaluate on a fixed local set of real videos spanning presenter, product, tutorial, screen capture and no-face content. Human review should compare the old and new rendered packages without knowing which version produced them. Automated tests should cover source preservation, composition execution, model absence and mask failure. Viewer click/watch outcomes remain a separate real-world experiment.
