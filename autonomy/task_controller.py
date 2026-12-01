"""
Task controller — main orchestration entrypoint for autonomous tasks.

Manages task lifecycle, timeout/kill mechanism, and execution coordination.
"""

import logging
import re
import time
import uuid
from typing import Optional, Tuple, Dict, Any
from urllib.parse import urlparse

from autonomy.task_models import (
    TaskSession,
    TaskStatus,
    TaskPlan,
    TaskPhase,
    TaskCheckpoint,
    PendingApproval,
    RiskLevel,
    BackendType,
)
from autonomy import task_store
from autonomy.task_planner import _SITE_HINT_BASE_URLS

logger = logging.getLogger("iris.autonomy.controller")

# Default timeout for stuck tasks (seconds)
DEFAULT_TASK_TIMEOUT = 300.0  # 5 minutes
MAX_TASK_TIMEOUT = 1800.0  # 30 minutes hard limit
_TARGET_SITE_RE = re.compile(
    r"\b((?:https?://)?(?:[\w-]+\.)+(?:com|org|net|io|edu|gov|co|app|dev|ai|msu))(?:/\S*)?\b",
    re.I,
)


class TaskController:
    """
    Main controller for autonomous task execution.

    Handles task creation, lifecycle management, timeout enforcement,
    and coordination with execution backends.
    """

    def __init__(self):
        self.active_session: Optional[TaskSession] = None

    def start_task(
        self,
        goal: str,
        timeout_seconds: Optional[float] = None,
        max_steps: Optional[int] = None,
    ) -> Tuple[TaskSession, str]:
        """
        Start a new autonomous task.

        Args:
            goal: High-level task description
            timeout_seconds: Maximum execution time before auto-kill (default 300s)
            max_steps: Maximum number of steps before stopping (default 50)

        Returns:
            (TaskSession, status_message)
        """
        # Validate and cap timeout
        if timeout_seconds is None:
            timeout_seconds = DEFAULT_TASK_TIMEOUT
        timeout_seconds = min(timeout_seconds, MAX_TASK_TIMEOUT)

        for existing in task_store.get_all_active_tasks():
            existing.status = TaskStatus.CANCELLED
            existing.completed_at = time.time()
            existing.blocker_message = f"Superseded by new task: {goal}"
            task_store.save_task(existing)
            task_store.unregister_active_task(existing.session_id)

        self.active_session = None

        # Create session
        session_id = f"task_{uuid.uuid4().hex[:12]}"
        session = TaskSession(
            session_id=session_id,
            goal=goal,
            normalized_goal=self._normalize_goal(goal),
            target_sites=self._extract_target_sites(goal),
            timeout_seconds=timeout_seconds,
            max_steps=max_steps or 20,
            status=TaskStatus.PENDING,
        )

        # Register and persist
        task_store.register_active_task(session)
        task_store.save_task(session)
        self.active_session = session

        logger.info(
            "Started task %s: goal=%r timeout=%.0fs max_steps=%d",
            session_id,
            goal,
            timeout_seconds,
            session.max_steps,
        )

        status_msg = (
            f"Task started: {goal}\n"
            f"Session ID: {session_id}\n"
            f"Timeout: {timeout_seconds:.0f}s | Max steps: {session.max_steps}"
        )

        return session, status_msg

    def get_active_task(self) -> Optional[TaskSession]:
        """Get the currently active task session."""
        if self.active_session:
            return self.active_session

        # Try to restore from store
        current = task_store.get_current_active_task()
        if current:
            self.active_session = current

        return self.active_session

    def cancel_task(self, session_id: Optional[str] = None) -> str:
        """
        Cancel an active task.

        Args:
            session_id: Specific task to cancel, or None for current active task

        Returns:
            Status message
        """
        if session_id:
            session = task_store.get_active_task(session_id)
        else:
            session = self.get_active_task()

        if not session:
            return "No active task to cancel."

        session.status = TaskStatus.CANCELLED
        session.completed_at = time.time()
        session.blocker_message = "Cancelled by user"

        task_store.save_task(session)
        task_store.unregister_active_task(session.session_id)

        if self.active_session and self.active_session.session_id == session.session_id:
            self.active_session = None

        logger.info("Cancelled task %s", session.session_id)
        return f"Cancelled task: {session.goal}"

    def check_timeout(self, session: TaskSession) -> bool:
        """
        Check if a task has timed out and kill it if necessary.

        Returns True if task was killed, False otherwise.
        """
        if not session.is_timed_out():
            return False

        logger.warning(
            "Task %s timed out after %.1fs (limit: %.1fs)",
            session.session_id,
            session.active_seconds(),
            session.timeout_seconds,
        )

        session.status = TaskStatus.TIMEOUT
        session.completed_at = time.time()
        session.error_message = (
            f"Task timed out after {session.active_seconds():.0f}s "
            f"(limit: {session.timeout_seconds:.0f}s)"
        )

        task_store.save_task(session)
        task_store.unregister_active_task(session.session_id)

        if self.active_session and self.active_session.session_id == session.session_id:
            self.active_session = None

        return True

    def check_step_budget(self, session: TaskSession) -> bool:
        """
        Check if a task has exhausted its step budget.

        Returns True if budget exhausted, False otherwise.
        """
        if not session.is_step_budget_exhausted():
            return False

        logger.warning(
            "Task %s exhausted step budget: %d/%d",
            session.session_id,
            session.current_step_count,
            session.max_steps,
        )

        session.status = TaskStatus.FAILED
        session.completed_at = time.time()
        session.error_message = (
            f"Task exhausted step budget: {session.current_step_count}/{session.max_steps} steps used"
        )

        task_store.save_task(session)

        return True

    def pause_for_approval(
        self,
        session: TaskSession,
        action_description: str,
        risk_level: RiskLevel,
        context: dict,
    ) -> PendingApproval:
        """
        Pause task execution and request user approval.

        Args:
            session: Active task session
            action_description: What action needs approval
            risk_level: Risk classification
            context: Additional context for the approval

        Returns:
            PendingApproval object
        """
        approval = PendingApproval(
            approval_id=f"approval_{uuid.uuid4().hex[:8]}",
            action_description=action_description,
            risk_level=risk_level,
            context=context,
        )

        session.pending_approval = approval
        session.status = TaskStatus.PAUSED_APPROVAL
        session.blocker_message = f"Waiting for approval: {action_description}"

        task_store.save_task(session)

        logger.info(
            "Task %s paused for approval: %s (risk: %s)",
            session.session_id,
            action_description,
            risk_level.value,
        )

        return approval

    def approve_pending_action(
        self,
        session: TaskSession,
        approved: bool,
        user_note: Optional[str] = None,
    ) -> str:
        """
        Respond to a pending approval request.

        Args:
            session: Task session with pending approval
            approved: Whether to approve or deny
            user_note: Optional note from user

        Returns:
            Status message
        """
        if not session.pending_approval:
            return "No pending approval for this task."

        session.pending_approval.approved = approved
        session.pending_approval.user_note = user_note

        if approved:
            session.status = TaskStatus.RUNNING
            session.blocker_message = None
            msg = f"Approved: {session.pending_approval.action_description}"
        else:
            session.status = TaskStatus.CANCELLED
            session.completed_at = time.time()
            session.blocker_message = "User denied approval"
            msg = f"Denied: {session.pending_approval.action_description}"

        task_store.save_task(session)

        logger.info(
            "Task %s approval %s: %s",
            session.session_id,
            "granted" if approved else "denied",
            session.pending_approval.action_description,
        )

        return msg

    def get_task_status(self, session_id: Optional[str] = None) -> str:
        """
        Get a human-readable status summary for a task.

        Args:
            session_id: Specific task ID, or None for current active task

        Returns:
            Status summary string
        """
        if session_id:
            session = task_store.get_active_task(session_id) or task_store.load_task(session_id)
        else:
            session = self.get_active_task()

        if not session:
            return "No active task."

        lines = [
            f"Task: {session.goal}",
            f"Status: {session.status.value}",
            f"Steps: {session.current_step_count}/{session.max_steps}",
        ]

        if session.plan and session.plan.current_phase():
            phase = session.plan.current_phase()
            lines.append(f"Current phase: {phase.objective}")

        if session.blocker_message:
            lines.append(f"Blocker: {session.blocker_message}")

        if session.error_message:
            lines.append(f"Error: {session.error_message}")

        if session.pending_approval:
            lines.append(f"Pending approval: {session.pending_approval.action_description}")

        last_cp = session.last_checkpoint()
        if last_cp:
            lines.append(f"Last checkpoint: {last_cp.message}")

        elapsed = session.elapsed_seconds()
        timeout_remaining = session.timeout_seconds - session.active_seconds()
        if session.status == TaskStatus.RUNNING:
            lines.append(f"Elapsed: {elapsed:.0f}s | Timeout in: {timeout_remaining:.0f}s")
        else:
            lines.append(f"Elapsed: {elapsed:.0f}s")

        return "\n".join(lines)

    def _normalize_goal(self, goal: str) -> str:
        """Normalize a goal string for matching and deduplication."""
        return goal.lower().strip()

    def _extract_target_sites(self, goal: str) -> list[str]:
        target_sites = []

        # Phase 1: regex-extract explicit dotted URLs from the goal
        for match in _TARGET_SITE_RE.finditer(goal or ""):
            raw = match.group(1)
            url = raw if raw.startswith(("http://", "https://")) else f"https://{raw}"
            parsed = urlparse(url)
            site = f"{parsed.scheme}://{parsed.netloc}"
            if site not in target_sites:
                target_sites.append(site)

        # Phase 2: scan for bare keyword hints (e.g. "d2l" → "https://d2l.msu.edu/d2l/home")
        goal_lower = (goal or "").lower()
        for keyword, resolved_url in sorted(_SITE_HINT_BASE_URLS.items(), key=lambda kv: len(kv[0]), reverse=True):
            if re.search(rf"\b{re.escape(keyword)}\b", goal_lower):
                resolved_host = urlparse(resolved_url).netloc
                # Only add if we don't already have this host from phase 1
                if not any(urlparse(s).netloc == resolved_host for s in target_sites):
                    target_sites.append(resolved_url)

        return target_sites

    def checkpoint(
        self,
        session: TaskSession,
        phase_id: str,
        step_id: Optional[str],
        observation: str,
        status: TaskStatus,
        message: str,
    ) -> TaskCheckpoint:
        """
        Create a checkpoint and persist the session.
        
        Args:
            session: Active task session
            phase_id: Current phase ID
            step_id: Current step ID (if applicable)
            observation: Observation summary
            status: Current task status
            message: Checkpoint message
        
        Returns:
            Created checkpoint
        """
        checkpoint = session.add_checkpoint(phase_id, step_id, observation, status, message)
        task_store.save_task(session)
        
        logger.debug(
            "Task %s checkpoint: %s (phase=%s step=%s)",
            session.session_id,
            message,
            phase_id,
            step_id or "none",
        )
        
        return checkpoint

    def complete_task(self, session: TaskSession, success: bool, message: str):
        """
        Mark a task as complete or failed.
        
        Args:
            session: Task session to complete
            success: Whether task completed successfully
            message: Completion message
        """
        session.status = TaskStatus.COMPLETE if success else TaskStatus.FAILED
        session.completed_at = time.time()
        
        if not success:
            session.error_message = message
        
        # Final checkpoint
        phase_id = session.plan.current_phase().phase_id if session.plan and session.plan.current_phase() else "final"
        self.checkpoint(session, phase_id, None, "", session.status, message)
        
        task_store.save_task(session)
        task_store.unregister_active_task(session.session_id)
        
        if self.active_session and self.active_session.session_id == session.session_id:
            self.active_session = None
        
        logger.info(
            "Task %s %s: %s",
            session.session_id,
            "completed" if success else "failed",
            message,
        )
    
    def execute_existing_task(self, session: TaskSession) -> Dict[str, Any]:
        """
        Re-execute an already-created task session (e.g., after resume offer accepted).

        Unlike run_task(), this does NOT supersede other active tasks; it simply
        re-registers the provided session as active and runs the executor on it.

        Args:
            session: An incomplete session previously created and persisted.

        Returns:
            Result dict with ok, status, message, session_id.
        """
        try:
            task_store.register_active_task(session)
            self.active_session = session
            session.status = TaskStatus.RUNNING
            session.last_active_at = time.time()
            task_store.save_task(session)

            logger.info(
                "Resuming existing task %s: goal=%r",
                session.session_id,
                session.goal,
            )

            from autonomy.task_executor import TaskExecutor
            executor = TaskExecutor(self)
            final_status, final_msg = executor.execute_task(session)

            return {
                "ok": final_status == TaskStatus.COMPLETE,
                "status": final_status.value,
                "message": final_msg,
                "session_id": session.session_id,
            }

        except Exception as exc:
            logger.error("Failed to execute existing task %s: %s", session.session_id, exc)
            return {
                "ok": False,
                "status": "failed",
                "message": str(exc),
                "session_id": session.session_id,
            }

    def run_task(
        self,
        goal: str,
        timeout_seconds: Optional[float] = None,
        max_steps: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        High-level method to start and execute a task in one call.
        
        Args:
            goal: Task goal
            timeout_seconds: Optional timeout override
            max_steps: Optional max steps override
        
        Returns:
            Result dict with status, message, session_id
        """
        try:
            # Start task
            session, start_msg = self.start_task(goal, timeout_seconds, max_steps)
            
            # Execute task
            from autonomy.task_executor import TaskExecutor
            executor = TaskExecutor(self)
            final_status, final_msg = executor.execute_task(session)
            
            return {
                "ok": final_status == TaskStatus.COMPLETE,
                "status": final_status.value,
                "message": final_msg,
                "session_id": session.session_id,
            }
        
        except Exception as exc:
            logger.error("Failed to run task: %s", exc)
            return {
                "ok": False,
                "status": "failed",
                "message": str(exc),
                "error": str(exc),
            }
