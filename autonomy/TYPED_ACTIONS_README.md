# Typed Action Contract — Step 2 Complete

## What Changed

Replaced freeform string actions with a **typed action schema** that enforces structured, validated browser actions.

### Core Problem Solved

**Before**: The planner emitted vague actions like:
- `click("top post")` — ambiguous text
- `fill("email field", "user@example.com")` — placeholder text as target
- `wait("page loads")` — meaningless prose

**After**: The planner must emit typed actions:
- `click("#post-card-0", context={"fallback_text": "top post"})` — CSS selector + fallback
- `fill("#email", context={"value": "user@example.com"})` — CSS selector + value in context
- `wait("load")` or `wait("selector:[data-loaded='true']")` — structured wait conditions

## New Files

### `autonomy/action_types.py`
Defines typed action classes:
- `NavigateAction(url)`
- `ClickAction(selector, fallback_text=None)`
- `FillAction(selector, value)`
- `PressKeyAction(key)`
- `WaitAction(kind, value=None)`
- `ExtractAction(kind, selector=None)`
- `SubmitAction(form_selector=None)`
- `DoneAction(result=None)`

Each action has a `to_dict()` method for TaskStep compatibility.

### `autonomy/action_validator.py`
Validates actions conform to the typed contract:
- `validate_action(action, target, context)` → `(is_valid, error_message)`
- Specific validators for each action type
- Enforces CSS selectors for click/fill
- Validates wait condition format
- Checks required context keys

## Modified Files

### `autonomy/task_planner.py`
- **Updated `_MICRO_PLANNER_SYSTEM` prompt** with strict typed contract rules
- **Added validation** after LLM output parsing
- **Rejects invalid actions** with clear error messages

Key rules enforced:
```
navigate:  target MUST be concrete URL
click:     target MUST be CSS selector, fallback_text in context
fill:      target MUST be CSS selector, value in context
wait:      target MUST be load|networkidle|selector:...|text:...|url:...
extract:   target MUST be url|title|text|links|forms|all|CSS_SELECTOR
```

### `autonomy/browser_executor.py`
- **Updated `click()`** to accept `context` dict with `fallback_text`
- **Updated `fill()`** to expect `value` in `context` dict
- **Simplified execution** — CSS selector primary, text fallback secondary

### `autonomy/browser_backends.py`
- **Updated `_execute_playwright_action()`** to pass context to click/fill

## Typed Action Contract

### Navigate
```python
{
  "action": "navigate",
  "target": "https://github.com/trending",
  "context": {}
}
```
- Target MUST be a concrete URL
- No semantic destinations

### Click
```python
{
  "action": "click",
  "target": "[data-testid='post-card']",
  "context": {"fallback_text": "Top Post"}
}
```
- Target MUST be CSS selector
- Optional `fallback_text` in context for text-based fallback

### Fill
```python
{
  "action": "fill",
  "target": "#email",
  "context": {"value": "user@example.com"}
}
```
- Target MUST be CSS selector
- Value MUST be in `context.value`

### Wait
```python
{
  "action": "wait",
  "target": "selector:[data-loaded='true']",
  "context": {}
}
```
Valid targets:
- `"load"` — wait for page load
- `"networkidle"` — wait for network idle
- `"selector:CSS"` — wait for selector
- `"text:TEXT"` — wait for text
- `"url:URL"` — wait for URL pattern

### Extract
```python
{
  "action": "extract",
  "target": "text",
  "context": {}
}
```
Valid targets:
- `"url"`, `"title"`, `"text"`, `"links"`, `"forms"`, `"all"`
- Custom CSS selector for specific extraction

### Press Key
```python
{
  "action": "press_key",
  "target": "Enter",
  "context": {}
}
```
- Target is key name: `Enter`, `Tab`, `Escape`, etc.

### Submit
```python
{
  "action": "submit",
  "target": "#login-form",
  "context": {}
}
```
- Target is optional form selector

### Done
```python
{
  "action": "done",
  "target": "",
  "context": {"result": "Task complete"}
}
```
- Marks phase complete

## Validation Flow

```
LLM Output
    ↓
parse_llm_json()
    ↓
Create TaskStep
    ↓
validate_action() ← ENFORCES TYPED CONTRACT
    ↓
    ├─ Valid → Execute
    └─ Invalid → Return None
           ↓
    Executor handles None gracefully:
    - Logs "Step planning failed"
    - Marks phase as failed
    - Tries next phase or fails task
```

### None Step Handling (Already Implemented)

The executor at `task_executor.py:174-184` already handles `None` steps gracefully:

```python
if not step:
    # Planning failed, mark phase as failed
    current_phase.error = "Failed to plan next step"
    logger.error("Step planning failed for phase: %s", current_phase.objective)
    
    # Try to advance to next phase
    if session.plan.advance_phase():
        continue
    else:
        self.controller.complete_task(session, False, "Planning failed")
        return TaskStatus.FAILED, "Failed to plan next step"
```

This ensures validation failures don't crash the executor — they're treated as planning failures and handled gracefully.

## Example: Before vs After

### Before (Vague)
```json
{
  "action": "click",
  "target": "sign in button",
  "context": {}
}
```
**Problem**: Executor tries multiple fuzzy strategies, often fails

### After (Typed)
```json
{
  "action": "click",
  "target": ".auth-button",
  "context": {"fallback_text": "Sign In"}
}
```
**Benefit**: Primary CSS selector, text fallback if needed, clear contract

## What This Fixes

### Problem 2: Vague Wait Conditions (FIXED)
- **Before**: `wait("page loads")` → just waits for DOM
- **After**: `wait("selector:[data-ready='true']")` → waits for specific condition

### Problem 3: Ambiguous Click Targets (FIXED)
- **Before**: `click("top post")` → tries text match, often wrong element
- **After**: `click("[data-testid='post-0']", {"fallback_text": "top post"})` → precise selector

### Problem 4: Fill Field Confusion (FIXED)
- **Before**: `fill("email", "user@example.com")` → tries placeholder/label/name
- **After**: `fill("#email", {"value": "user@example.com"})` → direct selector

## Benefits

✅ **Predictable execution** — No more fuzzy heuristics  
✅ **Clear failure modes** — Know exactly why an action failed  
✅ **Easier debugging** — Typed contract makes issues obvious  
✅ **LLM guidance** — System prompt enforces correct structure  
✅ **Validation layer** — Catches malformed actions before execution  

## Next Step

**Step 3**: Verify-after-action + loop breaker
- Add effect verification after every action
- Detect and break retry loops
- Track action signatures to prevent infinite retries

## Files Modified

- ✅ `autonomy/action_types.py` — New typed action classes
- ✅ `autonomy/action_validator.py` — New validation layer
- ✅ `autonomy/task_planner.py` — Updated prompt + validation
- ✅ `autonomy/browser_executor.py` — Updated click/fill signatures
- ✅ `autonomy/browser_backends.py` — Pass context to executor
- ✅ `autonomy/TYPED_ACTIONS_README.md` — This file
