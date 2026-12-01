"""
Tool executors for autonomous task control.

Provides high-level task management tools for starting, canceling,
and checking status of autonomous multi-step tasks.
"""

import logging
from typing import Any, Dict, Optional

from autonomy.task_controller import TaskController
from autonomy.task_context import format_task_status_summary

logger = logging.getLogger("iris.tools.autonomy")

# Shared controller instance
_controller = TaskController()


def start_autonomous_task(
    goal: str,
    timeout_seconds: float = 300.0,
    max_steps: int = 50,
    force_fresh: bool = False,
) -> Dict[str, Any]:
    """
    Start and execute a new autonomous multi-step task.

    If an incomplete session already exists for the same goal, Iris will offer
    to resume it instead of starting fresh. The user can accept (by calling
    resume_task) or decline (by calling cancel_active_task then re-requesting).
    Pass force_fresh=True to skip the resume check and always start a new session.

    Args:
        goal: High-level task description
        timeout_seconds: Maximum execution time (default 300s, max 1800s)
        max_steps: Maximum number of steps (default 50)
        force_fresh: If True, skip resume check and always start a new session

    Returns:
        Tool result dict with status and message
    """
    try:
        logger.info("Starting autonomous task: %s", goal)

        # --- Resume check ---
        if not force_fresh:
            from autonomy import task_store
            normalized_goal = goal.lower().strip()
            incomplete = task_store.find_incomplete_task_by_goal(normalized_goal)
            if incomplete:
                task_store.register_active_task(incomplete)
                _controller.active_session = incomplete
                logger.info(
                    "Incomplete session found for goal (id=%s status=%s) — offering resume",
                    incomplete.session_id,
                    incomplete.status.value,
                )
                phase_summary = ""
                if incomplete.plan and incomplete.plan.current_phase():
                    phase = incomplete.plan.current_phase()
                    phase_summary = f" (currently on: '{phase.objective}')"
                return {
                    "ok": True,
                    "resume_offered": True,
                    "session_id": incomplete.session_id,
                    "status": "resume_offered",
                    "result": (
                        f"An incomplete session for this goal already exists"
                        f"{phase_summary}. "
                        f"Would you like to resume it, or start fresh? "
                        f"\u2022 To resume: call resume_task (session will continue where it left off). "
                        f"\u2022 To start fresh: call cancel_active_task first, then try again."
                    ),
                }

        result = _controller.run_task(
            goal=goal,
            timeout_seconds=timeout_seconds,
            max_steps=max_steps,
        )

        return result

    except Exception as exc:
        logger.error("Failed to run autonomous task: %s", exc)
        return {
            "ok": False,
            "error": f"Failed to run task: {exc}",
        }


def get_active_task_status() -> Dict[str, Any]:
    """
    Get the status of the currently active task.
    
    Returns:
        Tool result dict with task status
    """
    try:
        active_task = _controller.get_active_task()
        
        if not active_task:
            return {
                "ok": True,
                "result": "No active task.",
            }
        
        status_summary = format_task_status_summary(active_task)
        
        return {
            "ok": True,
            "result": status_summary,
            "session_id": active_task.session_id,
            "status": active_task.status.value,
        }
    
    except Exception as exc:
        logger.error("Failed to get task status: %s", exc)
        return {
            "ok": False,
            "error": f"Failed to get task status: {exc}",
        }


def cancel_active_task(session_id: str = None) -> Dict[str, Any]:
    """
    Cancel the currently active task.
    
    Args:
        session_id: Optional specific task ID to cancel
    
    Returns:
        Tool result dict
    """
    try:
        status_msg = _controller.cancel_task(session_id=session_id)
        
        return {
            "ok": True,
            "result": status_msg,
        }
    
    except Exception as exc:
        logger.error("Failed to cancel task: %s", exc)
        return {
            "ok": False,
            "error": f"Failed to cancel task: {exc}",
        }


def continue_active_task(note: str = None) -> Dict[str, Any]:
    """
    Continue or resume the currently active task.
    
    Args:
        note: Optional note or context from the user
    
    Returns:
        Tool result dict
    """
    try:
        active_task = _controller.get_active_task()
        
        if not active_task:
            return {
                "ok": False,
                "error": "No active task to continue.",
            }
        
        from autonomy.task_models import TaskStatus
        
        # If waiting for approval, approve it
        if active_task.status == TaskStatus.PAUSED_APPROVAL and active_task.pending_approval:
            status_msg = _controller.approve_pending_action(
                active_task,
                approved=True,
                user_note=note,
            )
            return {
                "ok": True,
                "result": status_msg,
            }
        
        # Otherwise just acknowledge continuation
        return {
            "ok": True,
            "result": f"Continuing task: {active_task.goal}",
        }
    
    except Exception as exc:
        logger.error("Failed to continue task: %s", exc)
        return {
            "ok": False,
            "error": f"Failed to continue task: {exc}",
        }


def resume_task(session_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Resume an incomplete autonomous task session.

    If session_id is provided, loads and resumes that specific session.
    If not provided, resumes the currently registered active session.

    This is the tool to call when the user accepts a resume offer from
    start_autonomous_task (which returns status='resume_offered').

    Args:
        session_id: Optional session ID to resume. Defaults to current active task.

    Returns:
        Tool result dict with status and message
    """
    try:
        if session_id:
            from autonomy import task_store
            session = task_store.load_task(session_id)
            if not session:
                return {
                    "ok": False,
                    "error": f"Session {session_id} not found on disk.",
                }
        else:
            session = _controller.get_active_task()
            if not session:
                return {
                    "ok": False,
                    "error": "No active session to resume. Provide a session_id or start a new task.",
                }

        logger.info("Resuming task %s: %s", session.session_id, session.goal)
        result = _controller.execute_existing_task(session)
        return result

    except Exception as exc:
        logger.error("Failed to resume task: %s", exc)
        return {
            "ok": False,
            "error": f"Failed to resume task: {exc}",
        }


def test_playwright_browser(url: str = "https://google.com", headless: bool = False) -> Dict[str, Any]:
    """
    Test Playwright browser session.
    
    Args:
        url: URL to navigate to (default google.com)
        headless: Run in headless mode (default False for visibility)
    
    Returns:
        Tool result dict
    """
    try:
        from autonomy.browser_executor import BrowserExecutor
        
        logger.info("Testing Playwright browser: url=%s headless=%s", url, headless)
        
        executor = BrowserExecutor(headless=headless)
        
        # Navigate to URL
        nav_result = executor.navigate(url)
        
        if not nav_result.get("ok"):
            return {
                "ok": False,
                "error": f"Navigation failed: {nav_result.get('error')}",
            }
        
        # Get page state
        state = executor.get_state()
        
        return {
            "ok": True,
            "result": f"Playwright browser opened successfully in {'headless' if headless else 'headed'} mode",
            "url": state.get("url"),
            "title": state.get("title"),
            "visible": not headless,
        }
    
    except Exception as exc:
        logger.error("Failed to test Playwright browser: %s", exc)
        return {
            "ok": False,
            "error": f"Failed to test browser: {exc}",
        }
