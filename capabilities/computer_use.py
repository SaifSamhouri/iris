"""
Computer-Use Executor — closed-loop observe → act → verify → recover for UI tasks.

Implements a bounded step executor that runs multi-step screen goals with
automatic strategy fallback when individual steps fail.

Strategy per step:
  1. Observe: inspect app/window/page state
  2. Plan: ask LLM for the next concrete UI action
  3. Execute: run through ui_action_engine (DOM → AX → vision ladder)
  4. Verify: screenshot-check that the step had an effect
  5. Recover: escalate to next strategy tier on failure
  6. Loop until goal met or step budget exhausted
"""

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger("iris.computer_use")

_PLANNER_MODEL = "claude-sonnet-4-6"
_MAX_RETRIES_PER_STEP = 2
_OBSERVE_TIMEOUT = 6  # seconds per AX/DOM observe call


# ── Result types ─────────────────────────────────────────────────────────────

@dataclass
class StepResult:
    """Result of a single step in the executor."""
    step_number: int
    action: str
    target: str
    method: str
    ok: bool
    confidence: float = 0.0
    verification: Optional[str] = None
    error_message: Optional[str] = None
    retry_count: int = 0
    latency_ms: float = 0.0
    retryable: bool = True  # False means the failure is unrecoverable — halt the task


@dataclass
class TaskResult:
    """Result of a complete screen task execution."""
    ok: bool
    goal: str
    app: Optional[str]
    steps_taken: int
    stop_reason: str  # "complete" | "budget_exhausted" | "blocked" | "error"
    step_trace: List[StepResult] = field(default_factory=list)
    final_state: Optional[str] = None
    error_message: Optional[str] = None

    def to_summary(self) -> str:
        from capabilities.screen_state import blocked_state_message
        if self.ok:
            step_lines = [
                f"  \u2713 Step {s.step_number}: {s.action} '{s.target}' via {s.method}"
                for s in self.step_trace
            ]
            detail = ("\n" + "\n".join(step_lines)) if step_lines else ""
            return f"Done \u2014 {self.goal}.{detail}"
        else:
            human = blocked_state_message(self.stop_reason)
            hint = ""
            if self.step_trace:
                last = self.step_trace[-1]
                if last.verification:
                    hint = f" Last screen: \"{last.verification[:120]}\""
            return f"{human}{hint}"


# ── State observation ─────────────────────────────────────────────────────────

def _observe_state(app_hint: Optional[str] = None) -> Dict[str, Any]:
    """
    Inspect the current screen state.

    Returns a dict with:
      - app: frontmost app name
      - is_browser: whether Chrome is active
      - url: current Chrome tab URL (if browser)
      - page_text: visible page text (if browser, truncated)
      - ui_elements: list of visible UI elements (if native)
      - window_text: readable window text (if native)
      - window: frontmost window geometry {x, y, width, height, monitor_id}
      - ocr_text: OCR-extracted visible text (truncated, for state awareness)
    """
    state: Dict[str, Any] = {
        "app": None,
        "is_browser": False,
        "url": None,
        "page_text": None,
        "ui_elements": None,
        "window_text": None,
        "window": None,
        "ocr_text": None,
    }

    try:
        from accessibility import (
            get_frontmost_app,
            list_ui_elements,
            read_ui_text,
            chrome_get_page_url,
            chrome_get_page_text,
        )
        import subprocess

        # Get frontmost app
        script = 'tell application "System Events" to return name of first application process whose frontmost is true'
        result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=_OBSERVE_TIMEOUT)
        app_name = result.stdout.strip() if result.returncode == 0 else (app_hint or "Unknown")
        state["app"] = app_name
        state["is_browser"] = "chrome" in app_name.lower()

        if state["is_browser"]:
            try:
                state["url"] = chrome_get_page_url()
            except Exception:
                pass
            try:
                raw_text = chrome_get_page_text()
                state["page_text"] = raw_text[:2000] if raw_text else None
            except Exception:
                pass
        else:
            target_app = app_hint or app_name
            try:
                elements = list_ui_elements(target_app)
                state["ui_elements"] = elements[:1500] if isinstance(elements, str) else str(elements)[:1500]
            except Exception:
                pass
            try:
                text = read_ui_text(target_app)
                state["window_text"] = text[:1500] if text else None
            except Exception:
                pass

    except Exception as exc:
        logger.warning("_observe_state error: %s", exc)

    # Window geometry — independent of AX, always attempt
    try:
        from capabilities.window_state import get_frontmost_window
        state["window"] = get_frontmost_window()
    except Exception:
        pass

    # OCR text — gives planner visibility into what's literally on screen
    try:
        from capabilities.ocr import screen_text_summary
        ocr = screen_text_summary()
        state["ocr_text"] = ocr[:1500] if ocr else None
    except Exception:
        pass

    return state


def _state_to_prompt(state: Dict[str, Any]) -> str:
    """Format state dict into a concise prompt string for the LLM planner."""
    win = state.get("window")
    win_str = ""
    if win:
        win_str = f" (window at {win['x']},{win['y']} size {win['width']}x{win['height']}, monitor {win.get('monitor_id', 0)})"
    parts = [f"Frontmost app: {state.get('app') or 'unknown'}{win_str}"]
    if state.get("is_browser"):
        parts.append(f"Browser URL: {state.get('url') or 'unknown'}")
        if state.get("page_text"):
            parts.append(f"Page text (truncated):\n{state['page_text']}")
    else:
        if state.get("ui_elements"):
            parts.append(f"UI elements:\n{state['ui_elements']}")
        if state.get("window_text"):
            parts.append(f"Window text:\n{state['window_text']}")
        elif state.get("ocr_text"):
            parts.append(f"Visible text (OCR):\n{state['ocr_text']}")
    if state.get("is_browser") and state.get("ocr_text") and not state.get("page_text"):
        parts.append(f"Visible text (OCR):\n{state['ocr_text']}")
    return "\n".join(parts)


# ── Step planning ─────────────────────────────────────────────────────────────

_PLANNER_SYSTEM = """You are a UI automation planner for macOS. Given a goal and the current screen state, output the next single UI action to take.

Return ONLY a JSON object with these fields:
- "action": one of "click", "type", "menu", "scroll", "press_key", "submit", "done", "blocked", "copy", "paste", "select"
- "target": the target element (button name, text, selector, menu path, key name)
- "context": optional object with keys like "text" (for type), "selector" (for DOM), "app_name", "modifiers" (for press_key)
- "reasoning": brief explanation of this step AND the next 2-3 steps you expect to take afterward. Think ahead.
- "done": true if the goal appears already complete based on the current state

Rules:
- Prefer specific, unambiguous targets (exact button text, CSS selectors).
- For browser pages use CSS selector in context.selector when possible.
- For native apps use the exact button/field label as target.
- If goal is already achieved, set action to "done" and done to true.
- If you are blocked (e.g. need user input like a password), set action to "blocked".
- In the reasoning field, explain not just this step but also the next 2-3 steps you anticipate.
- Keep target short and exact.
- Microsoft Office apps (Word, Excel, PowerPoint) open to a home/splash screen where "Blank Document" is already selected. ALWAYS click the "Create" button (bottom right of the splash screen) to open a new blank document. Never click a template or recent file unless explicitly asked.
"""

def _plan_next_step(
    goal: str,
    state: Dict[str, Any],
    history: List[StepResult],
) -> Dict[str, Any]:
    """
    Ask the LLM to plan the next UI step given the current state and history.

    Returns a dict with keys: action, target, context, reasoning, done.
    """
    from capabilities.common import safe_groq_completion, parse_llm_json

    history_text = ""
    if history:
        lines = []
        for s in history[-4:]:  # last 4 steps
            status = "succeeded" if s.ok else f"FAILED ({s.error_message})"
            lines.append(f"  Step {s.step_number}: {s.action} '{s.target}' via {s.method} → {status}")
        history_text = "Recent steps:\n" + "\n".join(lines) + "\n"

    state_text = _state_to_prompt(state)

    user_content = (
        f"Goal: {goal}\n\n"
        f"{history_text}"
        f"Current screen state:\n{state_text}\n\n"
        "What is the next single UI action to take?"
    )

    try:
        import os
        import anthropic
        client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
        response = client.messages.create(
            model=_PLANNER_MODEL,
            max_tokens=400,
            system=_PLANNER_SYSTEM,
            messages=[{"role": "user", "content": user_content}],
        )
        raw = response.content[0].text.strip()
        return parse_llm_json(raw)
    except Exception as exc:
        logger.warning("_plan_next_step error: %s", exc)
        return {"action": "blocked", "target": "", "reasoning": f"Planner error: {exc}", "done": False}


# ── Goal completion check ─────────────────────────────────────────────────────

def _check_completion(goal: str, state: Dict[str, Any], history: List[StepResult]) -> bool:
    """
    Quick heuristic check: has the goal been completed based on state?
    The LLM planner also signals done=True, but this is a lightweight guard.
    """
    # If the last verify_action text mentions success keywords, consider done
    if history:
        last = history[-1]
        if last.verification and any(
            kw in last.verification.lower()
            for kw in ["success", "complete", "done", "opened", "logged in", "submitted", "saved"]
        ):
            return True
    return False


# ── Step execution with recovery ──────────────────────────────────────────────

def _execute_step_with_recovery(
    plan: Dict[str, Any],
    step_number: int,
    app_name: Optional[str],
) -> StepResult:
    """
    Execute a planned step with up to _MAX_RETRIES_PER_STEP recovery attempts.

    Recovery escalates through the strategy ladder:
      1. Try as planned (DOM/AX first via perform_ui_action)
      2. On failure retry with explicit vision fallback
    """
    from capabilities.ui_action_engine import perform_ui_action
    from capabilities.screen_control import verify_action

    action = plan.get("action", "click")
    target = plan.get("target", "")
    context = plan.get("context") or {}
    if app_name and "app_name" not in context:
        context["app_name"] = app_name

    t0 = time.time()
    last_result = None

    for attempt in range(_MAX_RETRIES_PER_STEP + 1):
        try:
            ui_result = perform_ui_action(action, target, context)
            latency = (time.time() - t0) * 1000

            if ui_result.ok:
                # Verify the step had an effect
                verify_text = None
                try:
                    verify_text = verify_action(f"{action} '{target}' succeeded")
                except Exception:
                    pass

                return StepResult(
                    step_number=step_number,
                    action=action,
                    target=target,
                    method=ui_result.method,
                    ok=True,
                    confidence=ui_result.confidence,
                    verification=verify_text,
                    retry_count=attempt,
                    latency_ms=latency,
                )
            else:
                last_result = ui_result
                if attempt < _MAX_RETRIES_PER_STEP:
                    logger.info("Step %d attempt %d failed (%s), retrying…", step_number, attempt + 1, ui_result.error_message)
                    # On retry, force vision by removing selector so ladder skips DOM
                    context.pop("selector", None)
                    time.sleep(0.5)

        except Exception as exc:
            logger.warning("Step %d attempt %d error: %s", step_number, attempt + 1, exc)
            if attempt == _MAX_RETRIES_PER_STEP:
                latency = (time.time() - t0) * 1000
                return StepResult(
                    step_number=step_number,
                    action=action,
                    target=target,
                    method="error",
                    ok=False,
                    error_message=str(exc),
                    retry_count=attempt,
                    latency_ms=latency,
                )

    latency = (time.time() - t0) * 1000
    err = last_result.error_message if last_result else "all attempts failed"
    return StepResult(
        step_number=step_number,
        action=action,
        target=target,
        method=last_result.method if last_result else "none",
        ok=False,
        confidence=0.0,
        error_message=err,
        retry_count=_MAX_RETRIES_PER_STEP,
        latency_ms=latency,
        retryable=last_result.retryable if last_result else True,
    )


# ── Main executor ─────────────────────────────────────────────────────────────

def execute_screen_task(
    goal: str,
    app_hint: Optional[str] = None,
    max_steps: int = 12,
) -> TaskResult:
    """
    Execute a multi-step screen goal using a bounded observe → act → verify → recover loop.

    Args:
        goal: Plain-English description of what to accomplish on screen.
        app_hint: Optional app name hint (e.g. "Chrome", "Finder") to focus observation.
        max_steps: Maximum number of UI steps before stopping (default 12).

    Returns:
        TaskResult with structured outcome, step trace, and stop reason.
    """
    from capabilities.screen_state import (
        start_session, end_session, is_interrupted,
        detect_blocked_state,
    )

    logger.info("execute_screen_task: goal=%r app_hint=%r max_steps=%d", goal, app_hint, max_steps)

    session = start_session(goal, app_hint)
    step_trace: List[StepResult] = []
    current_app: Optional[str] = app_hint
    last_state_text: Optional[str] = None

    # If an app_hint is given, ensure that app is open and frontmost before we
    # start observing — prevents the executor from acting on the wrong app.
    # Use AppleScript `activate` which both launches and brings to foreground reliably.
    if app_hint:
        import subprocess as _sp
        try:
            _sp.run(
                ["osascript", "-e", f'tell application "{app_hint}" to activate'],
                timeout=10,
                capture_output=True,
            )
            time.sleep(3.0)  # give the app time to fully open and render its window
        except Exception as _e:
            logger.warning("execute_screen_task: could not activate app %r: %s", app_hint, _e)

    def _make_result(ok, stop_reason, error_message=None) -> TaskResult:
        end_session()
        return TaskResult(
            ok=ok,
            goal=goal,
            app=current_app,
            steps_taken=len(step_trace),
            stop_reason=stop_reason,
            step_trace=step_trace,
            final_state=last_state_text,
            error_message=error_message,
        )

    try:
        for step_num in range(1, max_steps + 1):
            # Interruption check — user called cancel_screen_task
            if is_interrupted():
                logger.info("execute_screen_task interrupted at step %d", step_num)
                return _make_result(False, "interrupted")

            session.step_count = step_num

            # 1. Observe current state
            state = _observe_state(app_hint=current_app)
            last_state_text = _state_to_prompt(state)
            if state.get("app"):
                current_app = state["app"]
                session.app = current_app

            # Check OCR/visible text for blocked states before planning
            ocr_text = state.get("ocr_text") or ""
            early_block = detect_blocked_state(ocr_text)
            if early_block:
                return _make_result(False, early_block)

            # 2. Plan next step
            plan = _plan_next_step(goal, state, step_trace)
            logger.info("Step %d plan: %s", step_num, plan)

            action = plan.get("action", "")

            # Check planner signals
            if plan.get("done") or action == "done":
                return _make_result(True, "complete")

            if action == "blocked":
                reasoning = plan.get("reasoning") or ""
                block_type = detect_blocked_state(reasoning) or "blocked"
                return _make_result(False, block_type, reasoning)

            # 3. Execute step with recovery
            step_result = _execute_step_with_recovery(plan, step_num, current_app)
            step_trace.append(step_result)

            logger.info(
                "Step %d %s: %s '%s' via %s (retries=%d, %.0fms)",
                step_num,
                "OK" if step_result.ok else "FAIL",
                step_result.action,
                step_result.target,
                step_result.method,
                step_result.retry_count,
                step_result.latency_ms,
            )

            if not step_result.ok:
                session.record_failure(step_result.method)

            # 4. Check blocked state in verification output
            if step_result.verification:
                session.last_verified_state = step_result.verification
                block_type = detect_blocked_state(step_result.verification)
                if block_type:
                    return _make_result(False, block_type)

            # 5. Completion heuristic
            if _check_completion(goal, state, step_trace):
                return _make_result(True, "complete")

            # 6. Only halt on unrecoverable failure — transient failures let the
            # planner try a different approach on the next step.
            if not step_result.ok and not step_result.retryable:
                return _make_result(False, "blocked",
                                    f"Step {step_num} failed: {step_result.error_message}")

            # Settle pause
            time.sleep(0.4)

        return _make_result(False, "budget_exhausted")

    except Exception as exc:
        logger.error("execute_screen_task error: %s", exc)
        end_session()
        return TaskResult(
            ok=False,
            goal=goal,
            app=current_app,
            steps_taken=len(step_trace),
            stop_reason="error",
            step_trace=step_trace,
            error_message=str(exc),
        )
