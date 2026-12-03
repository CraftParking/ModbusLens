# PROGRESS — documentation handoff (vibe/documentation)

Branch base: main @ f6a450a (Datasheet page commit). PR: one draft PR, opened after the
first finished section. PR #21 (serial polling) is NOT merged as of branch creation, so
per-connection poll interval / min gap / back-off / cycle readout are NOT documented;
a clearly marked TODO sits at the bottom of this file and must be handled before the
PR leaves draft.

## Decision record (conservative choices, no questions asked)
- ONE source of truth for app + web docs would touch build/packaging (the in-app DOCS
  list is a Python literal inside documentation_dialog.py; generating it would change
  packaging and frozen-path lookups). Conservative choice: keep TWO copies
  (documentation_dialog.py DOCS list + docs/documentation.html) and add
  tests/test_documentation.py that fails on drift (titles, anchors, images, links).
- SVG diagrams: stored once under docs/assets/diagrams/, embedded inline on the website
  and rendered to pixmaps via QSvgRenderer (registered as Qt document resources) in the
  app. PySide6 ships QtSvg as part of the standard wheel — verify import + size impact,
  report in PR. Frozen-path lookup: load from the packaged docs/assets directory with
  the same resolver the app already uses for its resources; verify in Phase 5.
- PDF: print-CSS of the website page used to produce one PDF artifact attached to the
  PR (only committed if < 5 MB); build steps documented in the PR text.
- Context help menu entry: LAST, separate commit, only if zero behaviour change beyond
  opening the dialog at a chapter.

## Phase 0 — audit (topic / in app / on web / accurate / screenshots)

Existing chapters (18, parallel in both places): Getting Started, Menus & Toolbars,
Connecting to a Device, Address Table, Overview, Tags Monitoring, Device Profiles,
Raw Data, Trend, Server Mode, Scripting, Scanner, Serial Discovery, Diagnostic
Functions, Data Decoder, Multiple Windows, Troubleshooting, Tips & Safety.
9 screenshots in docs/assets/.

| Topic | In app | On web | Accurate today? | Missing screenshots |
|---|---|---|---|---|
| Getting Started | yes | yes | partly (app now starts empty; Restore Workspace exists) | main window current look |
| Menus & Toolbars | yes | yes | stale: Restore Last Workspace on Startup missing; System Logs/Clear All Logs in Diagnostics menu | menu screenshots |
| Connecting (TCP/Serial) | yes | yes | mostly; Recent Connections + auto-reconnect present | connection dialog |
| Address Table | yes | yes | mostly | live view |
| Overview | yes | yes | stale: device strip arrows, TX/RX lights, pinned values | overview current |
| Tags Monitoring | yes | yes | stale: groups now start collapsed, model/view table, group collapse by header click | tags table, Bit View |
| Device Profiles | yes | yes | stale: Local / mbmap Library / Community tabs, manufacturer tiles, drill-down, search, Datasheet page | profiles tabs |
| Raw Data | yes | yes | mostly | raw data view |
| Trend | yes | yes | mostly | trend view |
| Server Mode | yes | yes | mostly | server view |
| Scripting | yes | yes | mostly | script view |
| Scanner | yes | yes | mostly | scanner grid |
| Serial Discovery | yes | yes | mostly | discovery dialog |
| Diagnostic Functions | yes | yes | mostly | dialog |
| Data Decoder | yes | yes | mostly | dialog |
| Multiple Windows | yes | yes | yes | — |
| Troubleshooting | yes | yes | needs expansion (decision table per handoff) | — |
| Tips & Safety | yes | yes | mostly | — |

Missing entirely (from the handoff's required manual structure): Modbus Basics chapter
(15 sections), the in-depth Addressing chapter, Quick start in 5 minutes, Keyboard
shortcuts, Files and folders, FAQ, Settings reference, What ModbusLens never does,
What's new in this version, System requirements/Install/First start/Update/Uninstall,
Conventions, Appendices A–L, PDF manual.

### App inventory (walked in code + offscreen run; to be re-verified per chapter)
- Menus: File (New Window / New Session / Save Session / Load Session / Restore Last
  Workspace on Startup (checkable) / Exit); View > Theme (Light / Dark / Follow
  System); Tools (Device Settings… / IP Configuration / Show Safety Warning Again);
  Diagnostics (Find Devices / Network Discovery & Diagnostics / Serial Discovery /
  Modbus Diagnostic Functions / Decode Registers / System Logs / Clear All Logs);
  Help (Documentation / About with Features+Changelog+Updates tabs).
- Tabs: Overview, Address Table, Profiles, Trend, Server, Script, Scanner, Tags,
  Raw Data.
- Status bar: global TX/RX activity lights (TrafficIndicator, hardware-style blink,
  tooltip totals) + device strip with left/right scroll arrows.
- Profiles: Local / mbmap Library / Community modes with hint text; manufacturer tiles
  with drill-down and global search; View Profile pages incl. Datasheet (documents
  list, Open datasheet, Copy link); Share to Community (one-click submission,
  maintainer-reviewed; no account).
- Tags: model/view table; tag groups start collapsed, click a group header to
  collapse/expand; columns per DOCS chapter; write confirm dialog (default No).

## Work log
- Phase 0 done: audit table above, decisions recorded. Next: Phase 1 (Modbus Basics).

## RESOLVED (was TODO)
- PR #21 (per-connection poll interval + min gap, offline back-off, cycle readout)
  MERGED 2026-12-03 (squash 03fff73 on main). The gate is lifted: the polling features
  are documented in Phase 3 (Connecting to a Device: poll interval + min gap + Auto;
  Overview: back-off status + cycle readout; Troubleshooting: dead-device back-off
  behaviour). The old serial-polling PROGRESS.md is preserved as
  PROGRESS-serial-polling.md so both handoffs keep their logs.
- Phase 1 sec 1: what-is-modbus (app + web, drift-checked)
- Phase 1 sec 2: masters-and-slaves
- Phase 1 sec 3: modbus-flavours
- Phase 1 sec 4: unit-ids
- Phase 1 sec 5: modbus-data-model
- Phase 1 sec 6: function-codes
- Phase 1 sec 7: addressing-basics
- Phase 1 sec 8: data-types-and-byte-order
- Phase 1 sec 9: scaling-values
- Phase 1 sec 10: timing-and-polling
- Phase 1 sec 11: rs485-wiring
- Phase 1 sec 12: modbus-tcp-specifics
- Phase 1 sec 13: common-problems
- Phase 1 sec 14: writing-safely
- Phase 1 sec 15: further-reading (glossary, specs, reading path)
- Phase 1 COMPLETE: 15 Modbus Basics chapters in both surfaces, 33/33 in sync, 90/90 tests
- Phase 2 infra: 3 SVG diagrams in docs/assets/diagrams/ (fig-address-layers, fig-register-array, fig-address-flow); in-app QSvgRenderer 2x support in documentation_dialog; build_exe/build_appimage ship diagrams + QtSvg hidden import; installer.iss covers via dist/* recursion
- Phase 2 chapter: addressing-in-depth (Fig 1-3, Tables 1-4; full conversion table, 5/6-digit labels, hex, dialects, off-by-one sheet, worked example verified in code)
- Phase 3: menus-and-toolbars updated (Restore Last Workspace on Startup documented)
- Phase 3: overview updated (strip arrows, TX/RX lights, back-off status + card wording, Cycle readout)
- Phase 3: device-profiles updated (Local/mbmap Library/Community modes, manufacturer tiles + search + drill-in, Datasheet page, mbmap badge)
- Phase 3: tags-monitoring updated (group collapse, per-connection poll interval + min gap, Cycle readout, write verify + per-link scheduling)
- Phase 3: connecting-to-a-device updated (polling pace per connection: poll interval + min gap + Auto)
- Phase 3: NEW quick-start chapter (self-contained Server-tab tutorial)
- Phase 3: NEW keyboard-shortcuts chapter (end position, code-verified); inserter end-anchored after last data-doc-nav link
- Phase 3: NEW files-and-folders chapter (backslash fix: forward-slash Windows paths keep the in-app string valid)
- Phase 3: NEW what-modbuslens-never-does chapter (10 promises, each verified in code; honest no-lockout limitation)
- Phase 3: NEW settings-reference chapter (all ranges/defaults code-verified)
- Phase 3: NEW faq chapter (32 questions in 5 categories)

## Phase 3 status (in progress)
- DONE, updated stale chapters: menus-and-toolbars (Restore Last Workspace), overview
  (strip arrows, TX/RX lights, back-off, Cycle readout), tags-monitoring (group collapse,
  per-connection poll interval/min gap, write verify), device-profiles (mbmap Library,
  Datasheet page, three-mode toggle), connecting-to-a-device (polling pace section).
- DONE, new chapters: quick-start, keyboard-shortcuts, files-and-folders, faq (32 Q),
  settings-reference, what-modbuslens-never-does (claims verified in code).
- REMAINING: apply the What/When/Steps/See/Mistakes pattern to the remaining 13 chapters
  (getting-started, address-table, raw-data, trend, server-mode, scripting, scanner,
  serial-discovery, diagnostic-functions, data-decoder, multiple-windows, troubleshooting,
  tips-and-safety). Existing text verified accurate during audit; this is a presentation pass.
- Then Phase 4 (drift test + website furniture), Phase 5 (verification + screenshots + PDF).
- Phase 3 presentation pass: getting-started (updated closing pointers to Quick Start / Modbus Basics / FAQ / Settings Reference / Keyboard Shortcuts), address-table (+ Common mistakes: wrong function, writing past the map, 0-/1-based mode; + Related), raw-data (+ Related: Data Decoder, Addressing In Depth, Troubleshooting). check_docs OK, 102/102 tests, gui_write_test rc=0.
- Phase 3 presentation pass batch 2: trend / server-mode / scanner got Related topics. While appending, a full 40-chapter body-equality scan found 3 pre-existing app/web drifts, all fixed by syncing to the web copy after code verification: menus-and-toolbars (theme restart queue, top-bar pill selection + Connect/Disconnect Selected, Device Settings gating), overview (Remove Selected batch button; Remove All leaves zero devices), scripting (Device dropdown hidden for Server (Local); sample 10 position). Overview's web claim "last device can't be removed" was wrong vs code (overview_widget.py:754 allows it) -- corrected in BOTH surfaces to "Removing the last device is allowed and leaves zero devices". All 40 chapters now byte-identical between surfaces (verified strict). check_docs OK, 102/102 tests, gui_write_test rc=0.
- Phase 3 presentation pass batch 3: diagnostic-functions, data-decoder, multiple-windows got Related topics. check_docs OK, 102/102 tests, gui_write_test rc=0.
- Phase 3 presentation pass batch 4: troubleshooting (+ Related: FAQ, Common Problems, Tips & Safety, Settings Reference), tips-and-safety (+ Related: Writing Safely, Troubleshooting, FAQ). check_docs OK, 102/102 tests, gui_write_test rc=0.

## Phase 3 status: COMPLETE

All 40 chapters in sync, verified byte-identical between both surfaces (strict per-chapter check).
Presentation pass summary over the 13 remaining chapters:
- getting-started: outdated closing replaced with pointers to Quick Start / Modbus Basics block / FAQ / Settings Reference / Keyboard Shortcuts.
- address-table: + Common mistakes (wrong function, writing past the device map, 0-/1-based mode) + Related.
- raw-data, trend, server-mode, scanner, diagnostic-functions, data-decoder, multiple-windows, troubleshooting, tips-and-safety: + Related topics.
- scripting, serial-discovery: intentionally unchanged (already end with advice + cross-reference).
- Drift repairs found during the pass (pre-existing): menus-and-toolbars, overview, scripting app copies were stale vs web (synced after code verification); overview "last device can't be removed" claim corrected in both surfaces per overview_widget.py:754.

REMAINING: Phase 4 (tests/test_documentation.py; changelog/index/meta/sitemap; website furniture), Phase 5 (verification, screenshots, PDF artifact), final PR report.
- Phase 4 part 1: tests/test_documentation.py added -- 9 drift-prevention tests (byte-identical bodies, titles/order, nav==articles, anchor resolution, image files + alt paths + unused-diagram check, balanced parseable HTML, no placeholders, offscreen QTextDocument render + _diagram_image load for every bundled SVG). Caught and fixed a doubled leading newline the scanner sync had left in the app tuple. Full suite 111/111, check_docs OK, gui_write_test rc=0.
- Phase 4 part 2: website furniture + meta. documentation.html: skip-to-content link, aria-current on the scroll-spy's active nav link, back-to-top button; style.css: skip-link/back-to-top styles + a print stylesheet (topbar/sidebar/search/button hidden, black-on-white, no mid-table page breaks). documentation.html meta description updated for the full manual; sitemap documentation lastmod 2026-12-03; v2.4.0 changelog gained a documentation-rebuilt bullet in BOTH docs/changelog.html and the About dialog's changelog tab; index.html hero gained a "Read the manual" CTA. All pages balanced with zero dead anchors; 111/111 tests; check_docs OK; gui_write_test rc=0.

REMAINING: Phase 5 (full verification, screenshots, PDF artifact), final PR report.
- Phase 5: tools/generate_manual_pdf.py added -- renders the DOCS list (single source of truth) to docs/ModbusLens-Manual.pdf (A4, cover + contents + one page-break per chapter, SVG diagrams rasterized to 2x PNG at 640px content width). Verified by loading the PDF and rendering pages to images: cover, numbered contents, chapter text, tables, and all 3 diagrams (fig-address-layers, fig-register-array, fig-address-flow) fully visible and sharp. Also verified the in-app DocumentationDialog itself renders offscreen with readable text (sidebar + chapter pane). Website screenshots need a real browser (QtWebEngine needs libxcb-dri3/nss, not available in this sandbox) -- the site furniture changes are covered by the HTML-balance/anchor tests instead. Final: 111/111 tests, check_docs OK, gui_write_test rc=0.
