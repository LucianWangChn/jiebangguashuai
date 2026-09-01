---
name: make-beautiful-ppt
description: Generate a polished, design-consistent PowerPoint (.pptx) deck from structured content using the local pptxgenjs toolkit and dark-tech design system. Use for presentations, reports, proposals, or demo decks instead of ad-hoc document generation. Contains the reusable theme library path, component API, layout rules, and a verification step that renders the deck through PowerPoint.
---

# Make a beautiful PPT deck

1. If the user has not provided deck content, ask for or infer: audience, title, 3-7 sections, key messages, and any stats/architecture to visualize. Do not invent concrete numbers, device states, or evidence levels; mark unknowns as `UNKNOWN` or leave a clear placeholder.
2. Generate the deck with the local toolkit at `.local/ppt-toolkit/` (git-ignored; reinstall with `npm install pptxgenjs` inside that directory if `node_modules` is missing):
   - `theme.js` is the design system: `COLORS` / `FONTS` / `LAYOUT` tokens and the component API below.
   - `demo-deck.js` is a working example — read it first to see the exact calling convention.
   - Run `node .local/ppt-toolkit/<script>.js <output.pptx>`.
3. Always call `T.newDeck()` then `T.defineMasters(p)` before adding slides. Use only the theme components — do not hand-roll shapes/text with ad-hoc coordinates, or the deck loses visual consistency:
   - `addCover(p, {kicker, title, subtitle, meta})`
   - `addSection(p, num, title, subtitle)`
   - `addContent(p, {title, kicker, footer})` — returns the slide; add bodies to it
   - `addCardRow(s, items, {y, h})` — items: `{icon|num, head, text, color}`
   - `addSplit(s, {leftTitle, leftSub, rightItems, y, h})` — rightItems: `{head, desc, color}`
   - `addStatBand(s, stats, {y, h})` — stats: `{value, label, color}`
   - `addCTA(s, text, {y, color})`
   - `addClose(p, {title, subtitle})`
4. Design rules that keep the deck 精美:
   - 16:9 only (`LAYOUT.W=13.333, H=7.5`); dark background `0B1220`, near-white `EAF0FA` text, accent `37C2FF`, purple `7C5CFF`, gold `FFC24B`, green `3DDC97`, red `FF6B6B`.
   - Chinese text uses `Microsoft YaHei`; numbers/latin use `Segoe UI`.
   - One idea per slide, titles ≤ 24pt on content slides, body ≤ 14pt, max ~6 bullets, generous margins (body area x 0.55–12.78, y 1.5–6.4). Prefer cards, split layouts, and stat bands over raw bullet walls.
   - Keep 3-9 content slides per deck; each section can open with `addSection`.
5. After generating, verify the deck opens and renders:
   - Structural check: open the .pptx as a zip and confirm every expected `ppt/slides/slideN.xml` exists with the intended `<a:t>` text runs.
   - Visual check (PowerPoint COM, Windows): `New-Object -ComObject PowerPoint.Application`, `Presentations.Open(path, ReadOnly=$true, ...)`, `Export(dir, "PNG", 1600, 900)`, then `Close()` + `Quit()`. Inspect the PNGs (via an image-capable view or the user) for overflow, overlap, or missing content, and fix `theme.js`/script before delivering.
   - If a C-extension Python build fails in this repo (MSYS2 Python cannot build lxml/pillow wheels), do not fight it — the Node/pptxgenjs toolkit is the supported path.
6. Deliver the final .pptx path to the user. If the deck replaces an existing root-level deck, write the new file over that name or clearly name the new file; keep generated previews and scripts under `.local/` unless the user asks for them in the repo.
