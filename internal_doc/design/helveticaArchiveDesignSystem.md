# Dilligence Visual Design Reference — **Helvetica Archive**

> **Canonical Stylistic Reference for `FE-02` through `FE-16`**
> Whenever implementing or updating any frontend story in [`frontendImplementationStories.md`](../frontendImplementationStories.md), match the visual language, materiality, typography, color semantics, and data-visualization craft defined in this document and illustrated below.

![Helvetica Archive — FE-02 Reference Mockup](./helvetica_archive_fe02_reference.jpg)

---

## 1. Aesthetic Philosophy ("Swiss Financial Broadsheet × Museum Cartography")

Dilligence rejects generic dark-mode fintech clichés, neon glows, and floating SaaS cards. The interface should feel like a **living archival research monograph**—combining *Stripe Press*, *Financial Times* editorial precision, *Monocle*, and Edward Tufte cartographic diagrams:

* **Paper & Ink Materiality**: Warm cotton-vellum canvas, pure-ivory elevated sheets, and crisp `1px` architectural ink rules dividing space cleanly instead of heavy drop shadows or rounded gray boxes.
* **Typographic Authority**: High-contrast editorial serif display headings and monumental KPI numerals paired with surgical Swiss grotesque UI copy and tabular monospace identifiers/timestamps.
* **Restrained Chromatic Discipline**: Color carries strict semantic meaning—vermilion marks active navigation and Point-in-Time historical bookmarks; cobalt and forest teal render analytical ink and operational health; archival ochre washes the Time Machine frieze whenever viewing historical `as_of` state.
* **Chart-First Editorial Craft**: Visualizations (Universe composition, Corporate-Action Lineage DAGs, Health latency distributions, SCD2 temporal intervals) should look publication-grade—fine hairlines, translucent ink ribbons, tick graduations, stippled fills, and crisp leader-line annotations.

---

## 2. Design Tokens & Color Palette

| Role | Token Idea | Hex | Usage |
| :--- | :--- | :--- | :--- |
| **Primary Canvas (Vellum)** | `--bg-vellum` | `#F6F3EC` | Global app background, chart fields, reading canvas |
| **Elevated Sheet (Ivory)** | `--bg-ivory` | `#FCFBF8` | Slide-over drawers (`HealthStatusDrawer`, curation drawers), modals, active table rows |
| **PIT Historical Tint (Ochre Wash)** | `--bg-pit-wash` | `#EFE5CF` | Top `TimeMachineBar` frieze & subtle banner tint when `isHistorical === true` |
| **Primary Ink** | `--ink-primary` | `#1C1B18` | Headings, primary text, active switches, key borders |
| **Secondary Ink** | `--ink-secondary` | `#57534E` | Subtitles, metadata captions, axis labels |
| **Muted / Forthcoming Ink** | `--ink-muted` | `#8C857B` | Disabled/roadmap nav items (`Prices`, `Fundamentals`, `Ingestion Runs`), placeholders |
| **Architectural Hairline** | `--rule-hairline` | `#D8D2C5` | `1px` structural grid dividers, table row rules, double-hairline section breaks |
| **Strong Structural Rule** | `--rule-strong` | `#1C1B18` | Key header/footer separations, primary button outlines, active borders |
| **Editorial Vermilion** | `--accent-vermilion` | `#D9381E` | Active sidebar indicator bar, `PIT ARCHIVE` bookmark ribbon, critical alerts / `503` degraded states |
| **Cartographic Cobalt** | `--accent-cobalt` | `#1D4ED8` | Primary analytical ink, links, latency distribution curves, `Curate` mode active border accent |
| **Botanical Forest Teal** | `--accent-teal` | `#0F766E` | `OPERATIONAL` / `200 OK` health stamps, positive/active entity statuses, uptime dot matrices |
| **Archival Ochre** | `--accent-ochre` | `#C27803` | Historical/warning badges, quarantined corporate actions, secondary chart ribbons |

> [!IMPORTANT]
> Update `web/index.html` and `web/src/index.css` so the document root defaults to the **Helvetica Archive** light vellum surface (`#F6F3EC`) and primary carbon ink (`#1C1B18`) rather than dark `bg-slate-950`.

---

## 3. Typography System

* **Display & Monumental Numerals (Editorial Serif)**: `Instrument Serif`, `Newsreader`, or `Playfair Display` (fallback: `Georgia, serif`).
  * Use for: Wordmark (`Dilligence.`), page titles (`Point-in-Time Equity Universe`), drawer headings (`System Health`), sidebar chapter labels (`Universe`, `Issuers`, ...), and monumental hero metrics (`4.1 ms`, `14.6 ms`).
* **UI Controls & Prose (Swiss Grotesque)**: `Inter`, `Helvetica Neue`, or `Plus Jakarta Sans`.
  * Use for: Navigation sub-labels, form controls, filter pills, badges, table body text.
  * Uppercase tracked micro-labels (`10px–11px`, `tracking-[0.12em]`) for section eyebrows (`SECURITY MASTER`, `DIAGNOSTIC HEALTH SHEET`, `LISTED ISSUERS`).
* **Data, Codes & Temporal Intervals (Tabular Monospace)**: `JetBrains Mono` or `IBM Plex Mono` with `font-variant-numeric: tabular-nums`.
  * Use for: ISO dates (`2022-06-30`), half-open intervals (`[2018-04-01 → Present]`), truncated UUIDs, CIKs, ISIN/CUSIP/SEDOL/FIGI codes, MIC exchange codes (`XNYS`, `XNAS`), HTTP status (`GET /health · 200 OK`), and numeric table columns.

---

## 4. Core Component Patterns Across Stories

### Shell & Navigation (`FE-02`, `FE-04`)
* **Editorial Index Sidebar**: Numbered chapter list (`01 Universe` → `06 Corp. Actions`) separated by full-width `1px` hairlines. Active chapter gets a crisp `3px`–`4px` left **vermilion vertical ink bar** (`#D9381E`) and an ivory fill.
* **Forthcoming Volumes (Platform Roadmap)**: Separated below by a **double editorial hairline** (`border-double` or two `1px` rules 3px apart), headed in italic small-caps (`FORTHCOMING VOLUMES`) with muted non-interactive items (`Prices`, `Fundamentals`, `Ingestion Runs`).
* **Top Chronological Archival Frieze (`TimeMachineBar`)**:
  * Houses a subtle horizontal timeline scale with fine tick marks and micro density bars.
  * In **Historical PIT Mode**, the top frieze shifts to the warm ochre wash (`#EFE5CF`) and displays a high-contrast **vermilion bookmark tab** (`PIT ARCHIVE: YYYY-MM-DD`) paired with a crisp ink-bordered `Return to Live ↗` button.
* **Workspace Mode Switch (`Research` / `Curate`)**: Sculptural segmented ink-bordered pill. In `Curate` mode, subtly accentuate mutation zones or active outlines in **Cartographic Cobalt** (`#1D4ED8`) while keeping `<CurationGuard>` strict in `Research` mode.
* **Command Palette (`⌘K Quick Jump`)**: Ink-bordered trigger in the top bar opening an ivory-sheet modal with crisp hairline row divisions and monospace identifier scheme badges.

### System Health & Feedback (`FE-02`, `FE-03`)
* **Health Pill**: Compact ink-bordered capsule (`Systems: 2/2 OK · 4.1ms` with teal ink dot; switches to vermilion ink dot + border on `503 Degraded`).
* **Diagnostic Health Sheet (`HealthStatusDrawer`)**: Right slide-over ivory folio separated by a sharp `1px` ink rule and subtle sheet elevation. Displays each backing store (`PostgreSQL (dilligence)`, `ClickHouse (dilligence_ts)`) with square-edged status stamps (`OPERATIONAL` in forest teal / `DEGRADED 503` in vermilion), large serif latency readouts, cobalt KDE/ridge latency curves with stippled fill, 60-dot uptime matrices, and crisp bordered monospace error blocks when degraded.
* **RFC 9457 `ProblemAlert` & `AmbiguityResolutionDialog`**: Printed-notice aesthetic—ivory background, vermilion left accent rule, crisp monospace `code` / `constraint` / `X-Request-ID` stamps.

### Tables, Timelines & Drawers (`FE-03`–`FE-16`)
* **Data Grids (`DataTable`)**: Hairline horizontal ink dividers, zero zebra-striping clutter, uppercase tracked headers, generous breathing room, and tabular-numeral right alignment for numeric/ratio columns.
* **Temporal Primitives (`TemporalRangeBadge`, `TemporalIntervalBar`)**: Render half-open `[valid_from, valid_to)` intervals in crisp monospace brackets (`[2018-04-01 → Present]`) and minimalist ink-rule timeline tracks with a vermilion vertical marker for the active `as_of` cursor.
* **Visualizations (`FE-11` Universe, `FE-12` Lineage DAG, `FE-16` Replay)**:
  * **Palette**: Use the 4-ink cartographic set — Cobalt (`#1D4ED8`), Vermilion (`#D9381E`), Ochre (`#C27803`), Forest Teal (`#0F766E`) — with translucent overlapping ribbons (`opacity: 0.45–0.72`) and crisp `1px` ink strokes.
  * **Annotations**: Prefer clean hairline leader lines, graduated axis ticks, and direct typography over noisy floating tooltips alone.
  * **Lineage DAG (`FE-12`)**: Ivory instrument nodes with `1px` carbon-ink frames, hairline Bézier edges labeled with monospace ratios, and a distinct vermilion-stamped terminal sink node for `successor_instrument_id === null` liquidations.

---

## 5. Stylistic Do's & Don'ts

* **DO** use sharp or minimally rounded corners (`0px–4px` for sheets/stamps/rules; `6px` max for pills/buttons) to preserve architectural precision.
* **DO** separate layout zones with clean `1px` `#D8D2C5` or `#1C1B18` rules and generous whitespace.
* **DO** keep all numbers, dates, latencies, CIKs, UUIDs, and ratios strictly tabular (`tabular-nums`).
* **DON'T** introduce dark-mode panels, neon/glowing box shadows, glassmorphism blurs, or thick drop shadows.
* **DON'T** use generic pastel Tailwind badge pills when crisp square-edged archival stamps (`OPERATIONAL`, `PIT ARCHIVE`, `DELISTED`) fit the broadsheet hierarchy better.
