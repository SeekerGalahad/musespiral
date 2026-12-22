# musespiral Frontend UI Workbench Playbook

Self-contained engineering reference for AI agents modifying or redesigning Studio views (`#design`, `#article`, `#books`, `#sources`, `#insight`, `#prompts`, `#settings`, etc.) inside `modules/musespiral`.

## 1. Proven Closed-Loop Workflow

1. **Audit (Code + Live `1440×900` Light/Dark)**: Inspect source CSS/TS and live rendered `:8766` screenshots + computed contrasts/bounding boxes before designing.
2. **Design + Architecture 5Q + Prototype**:
   - Design using `ui.css` **宣纸 / 墨黑 / 朱砂 / 黛青** tokens with anti-template discipline (48px Command Header, 38px Subbar, crisp `1px solid var(--line-1)` borders, zero decorative `.amb` strips, `<= 76ch` centered reading column, non-modal right slide-over drawers).
   - Answer Architecture 5Q up front: **Q1** Single source of truth store; **Q2** Epoch/generation tokens + `AbortError` suppression; **Q3** Undo isolation (`addToHistory: false` / non-destructive `loc-*` merge); **Q4** `destroy()` cleanup + `beforeunload` save flush; **Q5** Pending IDs + mutex/debounce serialization.
   - Build a standalone interactive HTML prototype under `原型/` and audit Light/Dark contrast in a live browser before coding.
3. **Implement in Lazy Chunks**: Preserve Strangler Fig fallback (`.ms-*-legacy-hidden`, `?legacy_*=1`, `destroy()`). Run `tsc --noEmit` + targeted `vitest`.
4. **Serialized Build, Byte Gates, Redeploy & QA**:
   - Run `npm --prefix frontend run build && .venv/bin/python scripts/build_ui.py`
   - Run `pytest tests/test_architecture.py tests/test_dialect_gate.py tests/test_book_ui.py tests/test_wcag_contrast.py tests/test_materials_perf.py tests/test_build_ui.py tests/test_studio_ui.py -q`
   - Redeploy locally (`uv pip install --python ~/.musespiral/runtime/bin/python --no-deps --force-reinstall . && pm2 restart musespiral-studio`) keeping `bookengine :8792` healthy, and run `1440×900` Light & Dark browser QA.

## 2. Critical Implementation Patterns & Gotchas

- **Full-Bleed Viewport Lock**:
  - `musespiral/studio/ui_src/core.js` toggles top-level views via `el.hidden = name !== view`, **NOT `.is-active`**.
  - Lock `.container` per view safely:
    ```css
    .container:has(#view-<id>:not([hidden]) [data-ms-<key>-root="1"]) {
      max-width: none; width: 100%; min-height: 0; padding: 0;
      overflow: hidden; display: flex; flex-direction: column;
    }
    #view-<id>:not([hidden]):has([data-ms-<key>-root="1"]) {
      flex: 1; min-height: 0; height: 100%; display: flex; flex-direction: column;
    }
    ```
- **Theme Tokens & Dark-Mode Contrast Rules**:
  - Always use `core.css` variables (`--paper-0/1/2`, `--ink-1/2/3`, `--line-1/2`, `--vermilion`, `--indigo`, `--jade`, `--amber`, `--crimson`, `--wash`, `--tint`, `--fs-ui`, `--focus`, `.btn-sm`).
  - `--focus` MUST remain valid `outline` shorthand (`2px solid var(--vermilion)`), because `book_desk.css` uses `outline: var(--focus);` in 10+ selectors.
  - Never put `#fff` text on `var(--jade)` or `var(--amber)` in dark mode (`~2.0:1` contrast). Use `color-mix(in srgb, var(--jade) 16%, var(--paper-1))` + `color: var(--jade)` + `box-shadow: inset 0 0 0 1px color-mix(...)`.
  - Modal backdrops must use `rgba(0, 0, 0, .48)`, NEVER `color-mix(in srgb, var(--ink-1) ...)`, which turns white-foggy in dark mode.
- **Flex Narrow-Panel & SVG Safety**:
  - Inside `320px–360px` sidebars, avoid single-row flex beside `flex: none` long strings (caused `10×813px` vertical character wrapping in `.bk-pov-bar`); give text `flex: 1 1 200px; min-width: 0` and push secondary notices/actions to a full-width wrapped row (`flex: 1 1 100%`).
  - Dynamic SVG charts (`timelineLayout`) must compute `axisY` from `rows.length` rather than hardcoding pixel coordinates.
- **Async State & Keyboard Safety**:
  - Global list fetches (`loadMyMaterials`) must use their own generation token (`myMatGen`), NEVER the active session epoch (`sessionEpoch`), or mount reloads deadlock.
  - Session switching must synchronously set `pendingSlug` before `await` so rapid `A → B → A` clicks do not skip switching back to `A`.
  - Swallow `isAbortError(err)` silently when aborted by `abortKey`.
  - Guard global `keydown` handlers with `if (!(e.target instanceof Element)) return;` and check all shell modals (`#cp`, `#kbd-modal`, `#modal`, `#viewer`, `#clip-form`, view modals).
  - Never put `http://` or `https://` literals even inside `<input placeholder="...">` strings (`scripts/build_ui.py::verify_dist` forbids external URLs in built bundles).
  - Backend `_query_bool` in `musespiral/studio/payload.py` requires literal `'true'` / `'false'` (`'1'`/`'0'` returns HTTP 400).

## 3. Hard Byte & Architecture Gates (Measured 2026-12-16)

| Artifact | Hard Limit | Current Measured | Rule |
|---|---|---|---|
| `musespiral/studio/ui.html` | `<= 20,480 B` | `12,573 B` | Preserve all DOM IDs, 14 `<!--BUILD:VIEW:...-->` markers & `test_studio_ui.py` exact link/icon substrings |
| `musespiral/studio/assets/core.css` | `<= 40,960 B` | `39,806 B` | Put view CSS in per-view `.css`, keep `ui.css` global |
| `musespiral/studio/assets/core.js` | `<= 91,063 B` | `91,063 B` | **0 B headroom — DO NOT GROW `ui_src/core.js`** |
| `musespiral/studio/assets/dist/app.js` | gzip `<= 11,878 B` | gzip `11,734 B` | Keep entry minimal; all view logic inside dynamic `import()` chunks |
| `musespiral/studio/assets/views/compose.js` | `== 40,764 B` | `40,764 B` | **EXACT FROZEN — never modify `ui_src/views/compose.js`** |
| `musespiral/studio/assets/views/book.js` | `<= 40,000 B` / gz `<= 12,000 B` | `29,694 B` / gz `8,850 B` | Keep `bkParseRoute` / `bkSerializeRoute` in parity with `book_desk.ts` |
| `musespiral/studio/assets/views/book.css` | `<= 7,402 B` | `7,151 B` | Put writing-desk CSS into `frontend/src/views/book_desk.css` |
| `assets/dist/chunks/book_desk-*.js` | gzip `<= 24,576 B` | gzip `24,111 B` | Split non-core desk chrome helpers into lazy `book_desk_chrome.ts` |
| `assets/dist/chunks/book_desk-*.css` | gzip `<= 6,144 B` | gzip `4,824 B` | Keep desk CSS concise |
