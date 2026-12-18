---
name: "find-that-chat · Fuel Labs"
description: "Algorithmic Nature: ruled surfaces, a numbered fern and a plain original conversation."
colors:
  lime: "#c5e879"
  lime-hover: "#b4e757"
  lime-ink: "#263018"
  ground: "#f5f5ee"
  surface: "#fdfdf9"
  ink: "#252d23"
  muted: "#59644f"
  line: "#d6dccd"
  hover: "#ecefe7"
  selected: "#e7eed9"
  focus: "#516b25"
  product-focus: "#658134"
  product-selection: "#dcebbd"
  product-selection-ink: "#20231e"
  dark-ground: "#171d17"
  dark-surface: "#1d251c"
  dark-ink: "#eef2e5"
  dark-muted: "#afbca2"
  dark-line: "#364330"
  dark-hover: "#292f24"
  dark-selected: "#35442a"
  dark-focus: "#c2ef68"
  fern-stem: "#648347"
  fern-label: "#f3f4e9"
  app-ground: "#f7f8f9"
  app-surface: "#fdfdfe"
  app-ink: "#22262c"
  app-muted: "#59606b"
  app-line: "#32364b1c"
  app-hover: "#eceff2"
  app-selected: "#daebbf"
  app-focus: "#3c5877"
  app-dark-ground: "#181b20"
  app-dark-surface: "#202329"
  app-dark-ink: "#eff2f6"
  app-dark-muted: "#b1b9c4"
  app-dark-line: "#d5ddff21"
  app-dark-hover: "#2b3038"
  app-dark-selected: "#405035"
  app-dark-focus: "#adcfff"
typography:
  display:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "clamp(48px, 5.3vw, 68px)"
    fontWeight: 450
    lineHeight: 1.06
    letterSpacing: "-0.04em"
  headline:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "40px"
    fontWeight: 450
    lineHeight: 1.15
    letterSpacing: "-0.04em"
  section-title:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "30px"
    fontWeight: 450
    lineHeight: 1.2
    letterSpacing: "-0.03em"
  reader-title:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "17px"
    fontWeight: 500
    lineHeight: 1.3
    letterSpacing: "-0.02em"
  result-title:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "16px"
    fontWeight: 500
    lineHeight: 1.5
    letterSpacing: "-0.015em"
  query:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "17px"
    fontWeight: 400
    letterSpacing: "-0.015em"
  body:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.5
  reading:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.75
  product-body:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.65
  label:
    fontFamily: "Geist Mono, monospace"
    fontSize: "11px"
    fontWeight: 400
    lineHeight: 1.5
  action:
    fontFamily: "Geist, Arial, sans-serif"
    fontSize: "12px"
    fontWeight: 550
    lineHeight: 1.4
  code:
    fontFamily: "Geist Mono, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.7
rounded:
  square: "0"
  copy: "2px"
  composer: "20px"
  compact: "14px"
  code: "9px"
  control: "10px"
  dialog: "22px"
spacing:
  xs: "8px"
  sm: "12px"
  md: "16px"
  message: "24px"
  xl: "32px"
  section: "40px"
  wide: "48px"
  roomy: "64px"
components:
  button-primary:
    backgroundColor: "{colors.lime}"
    textColor: "{colors.lime-ink}"
    typography: "{typography.action}"
    rounded: "{rounded.control}"
    padding: "8px 12px"
  button-primary-hover:
    backgroundColor: "{colors.lime-hover}"
  button-secondary:
    backgroundColor: "transparent"
    textColor: "{colors.app-ink}"
    typography: "{typography.body}"
    rounded: "{rounded.control}"
    padding: "7px 12px"
  button-secondary-hover:
    backgroundColor: "{colors.app-hover}"
  search-field:
    backgroundColor: "{colors.app-surface}"
    textColor: "{colors.app-ink}"
    typography: "{typography.query}"
    rounded: "{rounded.composer}"
    padding: "0 11px 0 20px"
    height: "62px"
  search-field-reading:
    padding: "0 6px 0 14px"
    rounded: "{rounded.compact}"
    height: "42px"
  select-field:
    backgroundColor: "{colors.app-surface}"
    textColor: "{colors.app-ink}"
    rounded: "{rounded.control}"
    padding: "7px 10px"
  filter-panel:
    backgroundColor: "transparent"
    textColor: "{colors.app-muted}"
    rounded: "{rounded.square}"
    padding: "4px 0 16px"
  result-row:
    backgroundColor: "transparent"
    textColor: "{colors.app-ink}"
    typography: "{typography.result-title}"
    rounded: "{rounded.square}"
    padding: "15px 18px"
  result-row-current:
    backgroundColor: "{colors.app-hover}"
  reader:
    backgroundColor: "{colors.app-surface}"
    textColor: "{colors.app-ink}"
    typography: "{typography.reading}"
    rounded: "{rounded.square}"
  original-message:
    backgroundColor: "transparent"
    textColor: "{colors.app-ink}"
    typography: "{typography.reading}"
    rounded: "{rounded.square}"
    padding: "24px 16px"
  code-block:
    backgroundColor: "{colors.app-hover}"
    textColor: "{colors.app-ink}"
    typography: "{typography.code}"
    rounded: "{rounded.code}"
    padding: "16px"
  command-strip:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.square}"
    padding: "14px 16px"
  navigation:
    textColor: "{colors.ink}"
  dialog:
    backgroundColor: "{colors.app-surface}"
    textColor: "{colors.app-ink}"
    rounded: "{rounded.dialog}"
    padding: "28px"
    width: "min(480px, calc(100vw - 32px))"
---

# Design System: find-that-chat · Fuel Labs

## Overview

**Creative North Star: "Algorithmic Nature"**

A procedural fern illustrates how the app finds passages in a conversation. Its 72 uneven fragments form three fronds, with fictional words and passage numbers scattered around them. The standalone window has a fine iridescent rim. The same finish appears on the focused search field and the selected result. The product page keeps its original green palette.

A single search field, a list of chats and a compact reader share the available space. The embedded sample runs the same workspace as the installed tool.

**Key Characteristics:**

- Bundled Geist for brand, interface and original messages; Geist Mono for data labels, commands and code.
- Cool neutral app surfaces, fine rules and restrained lime actions.
- One code-generated fern reconstructed into 72 uneven fragments and loose words.
- Frosted controls, a softly tinted selection and solid backgrounds for conversation text.
- System-aware themes, visible focus and count-driven imagery without continuous animation.

## Colors

The app uses the app-prefixed colours in both themes. The original unprefixed colours describe the product page. The fern and lime continuation action are shared.

### Primary

- **Fresh Lime** (`lime`), **Lime Hover** (`lime-hover`) and **Lime Ink** (`lime-ink`): the filled continuation and install-copy actions, their app hover state and dark action label.
- The app uses blue keyboard focus in light and dark themes. The product page keeps its olive focus outline.

### Neutral

- The workspace moves from pale grey to charcoal. The search field has a translucent fill and the message pane is opaque.
- Ink and Muted separate the original text from dates, metadata and hints.
- A translucent rule separates rows. A pale spectrum marks the current row and a green tint highlights matching terms.
- Dark mode retains the same proportions, with dimmer edge highlights.
- **Fern Stem** and **Fern Label** (`fern-*`): fine botanical stems and light words drawn directly on the fern. Other loose words use Muted. The canvas is transparent; it has no pending fill or label background.

The app follows the system and remembers a System, Light or Dark choice. The product page follows the system; its embedded workspace uses the same app theme logic. Neutral roles change together rather than changing component shapes or reading order.

**The One Lime Action Rule.** Reserve lime fill for the principal action in the current context; supporting controls stay neutral.

## Typography

**Display Font:** Geist (with Arial and sans-serif fallbacks).

**Body Font:** Geist (with Arial and sans-serif fallbacks).

**Label/Mono Font:** Geist Mono (with a monospace fallback). Both bundled variable fonts cover weights (100–900) and use `font-display: swap`.

Geist carries the brand's clear, unhurried voice. Display text uses a lighter intermediate weight and tight tracking; message text remains regular with open leading. Small mono text belongs to actual data: dates, scan counts, speaker and match labels, attribution and interface hints. Normal controls and supporting prose can remain Geist.

### Hierarchy

- **Display** (`display`): the product headline, reducing to (46px) on narrow screens.
- **Headline** (`headline`): the app's home title, reducing to (31px). It hides when reading; the composer moves into the header.
- **Section title** (`section-title`): product sections, reducing to (27px).
- **Reader title** (`reader-title`): the compact conversation title, reducing to 15px. Allow two lines when the actions sit below the title.
- **Result title** (`result-title`): conversation titles; reading mode and narrow layouts use (14px).
- **Query** uses 17px at home, 15px in the desktop reader and 16px on phones.
- **Body** (`body`) and **Reading** (`reading`): interface prose and original messages. Messages stop at (72ch); result excerpts allow up to (78ch).
- **Product body** (`product-body`): page copy. The hero introduction has a (43ch) measure and reduces to (14px) on narrow screens.
- **Label** (`label`): small mono data. The app footer and scan caption use (10px); the mobile hero caption uses (9px). Speaker labels use weight (600).
- **Action** (`action`): compact continuation. The install-copy control uses the same size and weight with the product's inherited leading.
- **Code** (`code`): original fenced code. Product examples use (13px) and leading (1.8); the narrow install command uses (10px).

**The Two Faces Rule.** Use Geist for brand, controls and reading; use Geist Mono for data labels, commands and code.

## Layout

On desktop, a 12px outer inset leaves room for the rounded window. Main content has 40px gutters and a maximum width of 1144px. Search is capped at 760px, results at 920px and the open reader at 1440px. The result and message columns scroll independently.

Reading moves the 42px search field into the 62px header. The title and caption hide. Copy resume command and Download .md sit beside the title on large screens and below it on screens under 1100px. Results take 34% of the split view with a 260px minimum.

At 700px and below the frame disappears. The home search field is 56px tall. The single-pane reader places a 42px field below the wordmark. The thread uses up to 65dvh.

The product header caps at (1280px). The ruled hero caps at (1184px), pairing copy and fern in equal columns with a (48px) gap. The command, attribution and shared interactive workspace span below them. Below (1248px), the hero uses (32px) outer margins; below (700px), it stacks with (20px) margins and no vertical frame rules. The app iframe is (720px) high on desktop and (800px) on mobile. Text sections cap at (1080px), use ruled rows and stack their two-column examples on mobile.

Spacing tokens are a recurring vocabulary rather than a rigid grid. Keep compact controls distinct from the larger image, message and section intervals. Allow prose and commands to wrap within the available width.

## Elevation & Depth

A one-pixel spectrum outlines the window, focused field and Settings. Inset highlights and small shadows give buttons a raised edge. A broader shadow under the search field separates it from the page. The Settings backdrop blurs the underlying view.

**Reading surfaces.** Keep messages, code and ordinary rows opaque or flat. A single tinted band marks the current result.

## Shapes

The signature forms a fern silhouette from (72) uneven rectangular fragments along three fronds, with smaller detached edge pixels and transparent gaps. The live canvas remains (960×540), at (16:9). Loose mono words and passage numbers sit directly on some fragments and on the page background; no tile borders or boxed labels. The texture remains the original procedural CC0 fern.

The window and dialog use 22px corners, the composer 20px and the compact composer 14px. The result list shares a single 16px outline. Buttons and date inputs use 10px corners. Settings, Filters, Back and Search use small outline icons.

## Components

### Buttons

The lime continuation button stays compact. Supporting controls have a light top edge and a subtle shadow. Quiet actions stay flat. Raised buttons give 130ms press feedback on fine pointers when motion is allowed. Keyboard navigation and opening the reader are immediate.

### Inputs / Fields

The composer has focus on opening. The rim brightens and the search icon becomes heavier on focus. High-contrast modes add a solid outline. The custom clear button returns focus to search.

Project, app, date and Automatic / Exact words / Meaning selectors all sit behind one Filters control. The expanded panel is one row on wide screens, three columns at 701–935px and two columns on phones. Selects and dates retain the neutral Surface fill and control corner. Meaning is unavailable until ready in the installed app; the labelled public sample has its own supplied adapter.

### Navigation

Text wordmarks, small links and a bottom rule establish the header. The product navigation and attribution use small mono labels; the app Settings control has a gear icon. Attribution remains visible below the wordmark on mobile. Resource links and keyboard hints retain their functional treatments; the keyboard help line hides on narrow screens.

### Result Rows

Conversations are full-width ruled buttons with a title, app/project metadata, date and one matching excerpt line in the ordinary result list. Query terms use real `mark` elements in the selected tone. A tinted band marks the current row. Hover uses a neutral fill. The folder name and icon match the reader header. If folder names repeat, include enough of each parent path to tell them apart. Keep dates on the right and allow two lines for the excerpt in the narrow result column. Long titles ellipsize; metadata can wrap. No fern imagery appears in results.

### Reader and Original Messages

The reader is a flat Surface panel with a compact ruled top row. The header identifies the project folder, app and selected chat. Copy resume command explains how to resume in Terminal. Download .md saves all indexed turns of this chat for use in a new session. The reader never runs the command. Original messages retain their text, whitespace, paging and context. User and assistant messages have distinct classes and explicit speaker labels. User turns have a soft neutral tint with 12px corners; assistant turns remain plain. Both text columns share the same inset, without tails or alignment changes. Keep matching labels beside the speaker and timestamps on the right. Code is wrapped text in a neutral block with 9px corners. No fern imagery enters the reader.

The reader opens without a transition. The message area retains at least 60% of the tested laptop heights.

### Numbered Fern

The shared `nature.js` draws the original image through 72 uneven rectangular fragments arranged as three fern fronds. Fixed fictional words and passage numbers are scattered directly over the plant and surrounding page. The source is `assets/fern.jpg`, produced by `tools/generate_fern.py` with seed (148) and dedicated to CC0-1.0; no external photo or artwork is an input. Provenance is embedded in the JPEG and recorded in the release report.

At rest all pieces show. During a scan, only increased real saved-passage counts reveal more fragments. Revised total estimates alone do not reveal or erase pieces. Missing pieces remain fully transparent in both themes, and the small scan graphic contains no internal text; its separate caption reports the actual count. Image/font readiness and changed progress counts schedule a single coalesced redraw with `requestAnimationFrame`. There is no animation loop or animation timer, including under reduced motion. The image and renderer remain small enough to fit the brief's total visual budget of (300 KB), and drawing never consumes real chat words.

### Command Strips and Examples

The installation command is a square, thin-bordered Surface strip with wrapping Geist Mono text and an adjacent small lime copy button. It uses the v0.3.0 tag. Longer terminal and Python examples use the same square ruled vocabulary. Installation, attribution and the live sample remain real product content.

### Settings Dialog

A compact Surface modal uses the dialog corner, fine iridescent border and a blurred backdrop. Its width follows the frontmatter token, height caps at (85dvh), and overflow scrolls. Ruled groups contain appearance, explicit model/scan actions, history and local index controls. Appearance offers System, Light and Dark.

## Do's and Don'ts

### Do:

- **Do** retain bundled Geist for brand and reading, with small Geist Mono data labels, commands and code.
- **Do** use pale and dark neutral roles, fine rules and one lime action emphasis in the current context.
- **Do** keep the original fern, 72 uneven fragments and fixed fictional words consistent across its permitted placements.
- **Do** redraw scan imagery only for readiness or changed real progress counts, with no continuous animation.
- **Do** preserve original message text, readable measure, code wrapping, speaker distinction and visible keyboard focus.
- **Do** keep results and messages plain, with matching words marked in result excerpts.

### Don't:

- **Don't** place fern fragments in results or the reader, or source their labels from private chats.
- **Don't** add external photography or artwork to the original procedural fern.
- **Don't** replace ruled conversation rows or text sections with a grid of cards.
- **Don't** add animated glow, fake logos, emoji, decorative badges or unsupported claims.
- **Don't** place gradients or shadows behind messages or code.
- **Don't** add competing display fonts, broad lime backgrounds or motion that blocks typing or hides content.
