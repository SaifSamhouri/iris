# Iris Screen Control Roadmap — Final Plan

## Goal

Iris should operate the Mac like a real computer-use agent:

- understand what app and UI state is in front of her
- choose the most reliable control channel for the task
- take one or more UI actions
- verify what changed on screen
- retry with a better method when the first attempt fails
- complete multi-step screen tasks without feeling brittle

The target is not better demo clicks. The target is dependable desktop control that feels intentional.

---

## Current State

Today, Iris has useful screen-control primitives, but the architecture is still closer to one-shot automation than true computer use.

### What already exists

- `capabilities/screen_control.py`
  - pixel clicks via `find_and_click()`
  - typing, scrolling, key presses
  - screenshot-based verification via `verify_action()`
  - screen polling via `watch_screen()`
  - drag-and-drop via `drag_element()`
  - a basic Accessibility fallback via `click_by_accessibility()`
- `tools_day_one.py`
  - wrappers like `click_element`, `type_text`, `watch_for`, `drag_to`, `autofill_login`
- `tool_registry.py`
  - structured tool exposure for the above
- `accessibility.py`
  - stronger native/browser primitives already exist here:
    - `list_ui_elements()`
    - `click_button()`
    - `click_menu_item()`
    - `set_text_field_by_name()`
    - `read_ui_text()`
    - `chrome_execute_js()`
    - `chrome_fill_input()`
    - `chrome_click_element()`

### What is missing

- no general-purpose observe → act → verify → retry loop for screen tasks
- browser/DOM control is not the primary path in the structured runtime
- Accessibility control is too shallow for serious native app automation
- most tool results are plain strings instead of structured action/state payloads
- multi-monitor and window targeting are weak
- OCR/text anchoring is missing
- app-specific control strategies are mostly absent

### Core diagnosis

The current system still over-relies on:

- screenshot → vision guess → pixel click

A Jarvis-like system should prefer:

- DOM → Accessibility → keyboard shortcuts → OCR/text anchor → vision fallback

Vision should be the last resort, not the first instinct.

---

## North-Star Principles

### 1. Best control channel first

For every UI task, Iris should choose the strongest available control method in this order:

1. Browser DOM / JavaScript
2. macOS Accessibility tree
3. deterministic keyboard shortcuts
4. OCR / visible text anchoring
5. vision-based coordinate clicking

### 2. Every action is verified

No blind fire-and-forget clicks for multi-step tasks.

Every screen step should produce:

- the method used
- whether it succeeded
- what changed
- whether retry is sensible
- confidence for the next step

### 3. Multi-step UI work needs a bounded loop

Screen tasks should run inside a step budget with retries and fallbacks, not a single tool-selection pass.

### 4. Structured results beat English-only strings

UI tools should return structured machine-readable results first. Natural language can still be synthesized for the user afterward.

### 5. App-specific adapters beat generic clicking

Chrome, Finder, Messages, Mail, System Settings, and VS Code should have targeted control logic before generic vision-based behavior is used.

---

## Locked / Do Not Regress

- Existing humanized error behavior stays.
- Chrome remains the default path for website-opening requests.
- Screen control still depends on macOS Accessibility permission and should surface permission failures clearly.
- Existing tools should keep working while stronger paths are introduced.
- Temporary screenshots may be used for execution, but raw screenshots should not be stored persistently by default.
- Any destructive or high-risk action should still respect existing safety expectations.

---

## Success Gates

Do not judge this project by a single average score. Gate it by category.

| Category | Gate |
|---|---|
| Browser UI tasks | 95% success on scripted task suite without needing vision for ordinary pages |
| Native app UI tasks | 90% success across Finder, System Settings, Chrome, Mail/Messages basics |
| Multi-step login flows | 85% success on a representative site set, with graceful 2FA handoff |
| Automatic recovery | 80% of first-step failures recovered by fallback method |
| Latency | p95 per UI step under 4s for non-vision paths; vision fallback measured separately |
| Safety | zero silent destructive retries |

A phase is complete only when its exit criteria pass, not when the implementation feels done.

---

## Phase 0 — Baseline, Instrumentation, and Eval Harness

Do not start shipping major screen-control behavior changes without a dedicated eval harness.

### Deliverables

- `eval_screen_control.py` with stubbed and live modes
- a JSON task matrix for screen tasks
- per-step telemetry for screen operations
- baseline measurements of current reliability

### What to measure

For each screen task, capture:

- frontmost app
- chosen method (`dom`, `ax`, `shortcut`, `ocr`, `vision`)
- action type (`click`, `type`, `menu`, `drag`, `submit`, `verify`)
- retry count
- latency per step
- final task outcome
- whether fallback was needed

### Task categories

Minimum coverage:

- browser navigation and clicking
- native app button/menu clicks
- text field fill and submit
- drag-and-drop
- login flows
- mixed requests like “open X and click Y”
- failure recovery cases

### Target files

- new: `eval_screen_control.py`
- new: `eval_screen_control_matrix.json`
- `capabilities/screen_control.py`
- `tool_runtime.py`

### Exit criteria

- baseline reliability documented
- telemetry visible in logs
- dry-run eval usable during development
- live smoke suite identified and small enough to run repeatedly

---

## Phase 1 — Promote Strong Control Primitives into the Structured Tool Layer

This is the highest-ROI phase.

Right now, Iris already has better native/browser primitives in `accessibility.py`, but the structured tool path barely uses them.

### Primary objective

Expose stronger non-vision UI operations as first-class tools.

### Add or promote tools for

- listing visible UI elements in the front app/window
- clicking named UI buttons/elements via Accessibility
- clicking menu items
- setting text fields by label or description
- reading visible UI text from the front window
- Chrome JavaScript execution for controlled browser tasks
- filling browser inputs by selector
- clicking browser elements by selector
- keyboard shortcuts with modifiers
- double click
- right click
- hover
- clear focused field
- focus app/window

### Expected implementation shape

Either:

- move `accessibility.py` under `capabilities/` and make it the canonical native UI module

or:

- keep the file where it is, but route all structured tool access through one consistent wrapper layer

The important part is not the file name. The important part is one canonical source of truth for native/DOM UI control.

### Tool surface to add

Examples of concrete tools to expose:

- `press_hotkey(keys)`
- `double_click_element(description)`
- `right_click_element(description)`
- `hover_element(description)`
- `list_ui_elements(app_name=None, element_type=None)`
- `click_ui_element(app_name, element_name)`
- `click_menu(app_name, menu_name, item_name)`
- `set_ui_text(app_name, field_description, text)`
- `read_window_text(app_name=None)`
- `chrome_run_js(script)`
- `chrome_click_selector(selector)`
- `chrome_fill_selector(selector, value)`

### Tool spec requirements

Each tool description must clearly state:

- use case
- non-use case
- when it beats pixel clicking
- when it should be preferred over `click_element`
- argument extraction rules
- direct-response vs synthesized-response behavior

### Target files

- `tool_registry.py`
- `tools_day_one.py`
- `tool_runtime.py`
- `accessibility.py` or replacement canonical module

### Exit criteria

- ordinary Chrome interactions prefer DOM paths
- ordinary native button/menu/text-field interactions prefer Accessibility paths
- at least 80% of common UI tasks no longer require a vision click as the first action

---

## Phase 2 — Build a Unified UI Action Engine with a Strategy Ladder

Once the better primitives are exposed, the next step is to stop treating them as isolated tools.

### Primary objective

Create a unified action engine that chooses the best method for a requested UI action.

### Strategy ladder

For a request like “click the compose button” or “enter my email,” the engine should try:

1. DOM selector / browser JS
2. Accessibility tree search
3. keyboard shortcut if there is a reliable shortcut
4. OCR/text anchor on screen
5. vision-based coordinate click

### New abstraction

Introduce a central method such as:

- `perform_ui_action(action, target, context=None)`

It should return a structured result like:

```json
{
  "ok": true,
  "method": "ax",
  "action": "click",
  "target": "Compose button",
  "app": "Mail",
  "details": {
    "element_name": "Compose",
    "window": "Inbox"
  },
  "retryable": false,
  "confidence": 0.94
}
```

### Refactors in this phase

- refactor `find_and_click()` to use shared screenshot + timeout helpers
- stop duplicating raw vision call logic inside `find_and_click()`
- make click/drag/hover/double-click share the same locator pipeline
- make `type_text()` and clear-field behavior part of a shared form-interaction layer

### Target files

- new: `capabilities/ui_action_engine.py`
- `capabilities/screen_control.py`
- `tools_day_one.py`
- `tool_registry.py`

### Exit criteria

- a single code path chooses the control strategy
- tool outputs become structured enough for reasoning and retries
- DOM/AX methods can cleanly fall through to OCR/vision when needed

---

## Phase 3 — Add a Closed-Loop Computer-Use Executor

This is where Iris starts feeling less like a collection of tools and more like an operator.

### Primary objective

Add a bounded observe → act → verify → recover loop for UI tasks.

### Executor shape

Introduce a task executor for screen goals, for example:

- `execute_screen_task(goal, app_hint=None, max_steps=8)`

### Per-step loop

Each iteration should:

1. inspect the current app/window/screen state
2. propose the next UI step
3. execute the step through the action engine
4. verify what changed
5. retry with a fallback method if the step failed
6. stop when the task is complete or the step budget is exhausted

### Good candidate tasks for first rollout

- “open Gmail and click Compose”
- “log me into X”
- “open Finder and drag this file into that folder”
- “open settings and enable dark mode”
- “go to YouTube and search for Detroit Lions highlights”

### Runtime integration

Screen-heavy multi-step intents should route to the executor instead of emitting one isolated screen tool at a time.

This likely means:

- a dedicated screen/computer-use tool in the structured runtime
- or a screen-task branch inside `tool_runtime.py`

### Guardrails

- bounded step count
- bounded retry count per step
- explicit stop reasons
- no silent loops

### Target files

- new: `computer_use.py` or `capabilities/computer_use.py`
- `tool_runtime.py`
- `tools_day_one.py`
- `capabilities/ui_action_engine.py`

### Exit criteria

- multi-step screen tasks can adapt after a failed first action
- Iris can finish common browser/native flows without the user restating each step
- failures surface as clear stop reasons, not vague “didn’t work” strings

---

## Phase 4 — Upgrade Perception: OCR, Windowing, and Multi-Monitor Awareness

The action loop only becomes reliable when perception improves.

### Primary objective

Give Iris better non-LLM visibility into what is on screen.

### Additions in this phase

- OCR for visible text extraction and text anchoring
- frontmost window metadata
- multi-monitor inventory and active-window monitor detection
- coordinate translation tied to window/screen bounds
- optional short-lived screen-state cache for repeated checks within one task

### Why this matters

Right now, a lot of tasks depend on a model visually guessing where something is. OCR and window geometry allow much more deterministic behavior.

### Concrete outcomes

- “click the button labeled Continue” can use OCR/AX before vision
- “type in the email field” can target the correct window and field more reliably
- actions on a second monitor no longer depend on the main screen size alone

### Target files

- `capabilities/screen_control.py`
- new: `capabilities/ocr.py`
- new: `capabilities/window_state.py`
- `capabilities/background_monitor.py`

### Exit criteria

- text-based targeting works even when Accessibility is incomplete
- window/screen coordinates are monitor-aware
- verification becomes faster and more deterministic for common tasks

---

## Phase 5 — Build App Adapters for the Highest-Value Surfaces

Generic control is necessary. App adapters are what make it feel polished.

### Priority order

1. Google Chrome
2. Finder
3. Messages / Mail
4. System Settings
5. VS Code / Cursor

### Chrome adapter

Add app-specific helpers for:

- reading URL/title/state
- searching page text
- clicking likely buttons/links by semantic text
- form filling
- waiting for navigation and ready states
- extracting visible content without screenshot OCR when possible

### Finder adapter

Add helpers for:

- selecting files/folders
- opening folders
- moving/copying items
- using menu items or shortcuts when drag-and-drop is unnecessary

### Messages / Mail adapter

Add helpers for:

- selecting threads
- reading visible conversation text
- composing and sending drafts through native UI control when needed

### System Settings adapter

Add helpers for:

- opening panes
- searching settings
- toggling switches reliably

### Target files

- new: `capabilities/apps/chrome_adapter.py`
- new: `capabilities/apps/finder_adapter.py`
- new: `capabilities/apps/messages_adapter.py`
- new: `capabilities/apps/settings_adapter.py`
- `tool_runtime.py`
- `tool_registry.py`

### Exit criteria

- frequent apps use app-aware strategies before generic screen control
- common user intents in those apps complete with fewer retries and lower latency

---

## Phase 6 — Safety, State, and Background Autonomy

This phase makes the system usable for long-running tasks, not just single commands.

### Primary objective

Add durable control-state handling without turning the system into an uncontrolled autonomous loop.

### Additions in this phase

- richer background monitors that can wake a pending task when a screen condition changes
- turn-local state for current screen goal, current app, recent failed methods, and last verified state
- explicit interruption handling
- better stop conditions for blocked states like permission prompts, captchas, or 2FA screens

### Important boundary

Iris should be more autonomous, but not unbounded.

The system should know when to:

- continue
- retry differently
- ask the user for required input
- stop safely

### Target files

- `capabilities/background_monitor.py`
- `tool_runtime.py`
- `memory.py` if short-lived state needs a structured home
- `personality.py`

### Exit criteria

- long-running screen tasks can pause and resume cleanly
- blocked states are explained naturally
- the user can interrupt a screen task without leaving Iris confused

---

## Recommended Implementation Order

Do not try to do every phase at once.

### Recommended first slice

1. Phase 0 baseline and telemetry
2. Phase 1 tool promotion
3. Phase 2 unified action engine

That sequence gives the fastest improvement in real-world reliability.

### Recommended second slice

4. Phase 3 closed-loop executor
5. Phase 4 perception upgrades

That sequence turns the stronger primitives into a true computer-use system.

### Recommended third slice

6. Phase 5 app adapters
7. Phase 6 background autonomy and state

That sequence makes Iris feel polished instead of merely capable.

---

## Concrete Phase-1 Build List

If we start immediately, Phase 1 should specifically do the following:

1. expose Accessibility and Chrome DOM primitives in `tool_registry.py`
2. add wrappers in `tools_day_one.py`
3. update tool descriptions so DOM/AX paths are preferred over pixel clicks
4. add hotkey / double-click / right-click / hover support
5. unify native/browser control under one canonical module boundary
6. verify that browser flows stop defaulting to screenshot-clicks first

This is the highest-leverage near-term upgrade.

---

## Concrete Phase-2 Build List

1. create `ui_action_engine.py`
2. define structured `UIActionResult` payloads
3. refactor `find_and_click()` into a fallback strategy instead of the default strategy
4. make all pointer actions share one locator/verification pipeline
5. make field-entry logic share focus/clear/type/submit helpers

---

## Concrete Phase-3 Build List

1. add a screen-task executor with a step budget
2. teach runtime when to use it
3. support recovery after failed steps
4. return a step trace for debugging and evals
5. ship with a narrow first scope: browser/login/settings flows

---

## Summary

| Phase | What | Why |
|---|---|---|
| 0 | Baseline, telemetry, eval harness | Measure real reliability before changing behavior |
| 1 | Expose strong AX and Chrome DOM tools | Biggest immediate reliability win |
| 2 | Unified action engine with strategy ladder | Stops the system from defaulting to pixel clicks |
| 3 | Closed-loop computer-use executor | Makes Iris adaptive across multi-step UI work |
| 4 | OCR, windows, and multi-monitor awareness | Improves targeting and verification quality |
| 5 | App adapters | Makes common apps feel polished and intentional |
| 6 | Safety, state, and background autonomy | Enables longer-running and more resilient UI tasks |

The one-sentence version: promote the strong native/browser primitives first, add a strategy ladder so vision becomes the fallback instead of the default, then build a bounded computer-use loop that can observe, act, verify, and recover like an actual operator.
