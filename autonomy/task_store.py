"""
Task persistence and storage.

Manages in-memory active task registry and disk persistence under ~/.iris/tasks/
"""

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

from autonomy.task_models import TaskSession, TaskStatus

logger = logging.getLogger("iris.autonomy.task_store")

_TASK_DIR = Path.home() / ".iris" / "tasks"
_ACTIVE_TASKS: Dict[str, TaskSession] = {}
_LOCK = threading.Lock()


def _ensure_task_dir():
    """Ensure the task storage directory exists."""
    try:
        _TASK_DIR.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        logger.warning("Could not create task directory: %s", exc)


def _task_file_path(session_id: str) -> Path:
    """Get the file path for a task session."""
    return _TASK_DIR / f"{session_id}.json"


def save_task(session: TaskSession) -> bool:
    """
    Persist a task session to disk.
    
    Returns True if successful, False otherwise.
    """
    try:
        _ensure_task_dir()
        path = _task_file_path(session.session_id)
        data = session.to_dict()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        logger.debug("Saved task %s to %s", session.session_id, path)
        return True
    except Exception as exc:
        logger.error("Failed to save task %s: %s", session.session_id, exc)
        return False


def load_task(session_id: str) -> Optional[TaskSession]:
    """
    Load a task session from disk.
    
    Returns the session if found, None otherwise.
    """
    try:
        path = _task_file_path(session_id)
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        session = TaskSession.from_dict(data)
        logger.debug("Loaded task %s from %s", session_id, path)
        return session
    except Exception as exc:
        logger.error("Failed to load task %s: %s", session_id, exc)
        return None


def delete_task(session_id: str) -> bool:
    """
    Delete a task session from disk.
    
    Returns True if successful, False otherwise.
    """
    try:
        path = _task_file_path(session_id)
        if path.exists():
            path.unlink()
            logger.debug("Deleted task %s from %s", session_id, path)
        return True
    except Exception as exc:
        logger.error("Failed to delete task %s: %s", session_id, exc)
        return False


def list_task_ids() -> List[str]:
    """
    List all task session IDs stored on disk.
    
    Returns a list of session IDs.
    """
    try:
        _ensure_task_dir()
        return [
            path.stem
            for path in _TASK_DIR.glob("*.json")
        ]
    except Exception as exc:
        logger.error("Failed to list tasks: %s", exc)
        return []


def register_active_task(session: TaskSession):
    """Register a task as active in the in-memory registry."""
    with _LOCK:
        _ACTIVE_TASKS[session.session_id] = session
    logger.info("Registered active task: %s", session.session_id)


def unregister_active_task(session_id: str):
    """Remove a task from the active registry."""
    with _LOCK:
        _ACTIVE_TASKS.pop(session_id, None)
    logger.info("Unregistered active task: %s", session_id)


def get_active_task(session_id: str) -> Optional[TaskSession]:
    """Get an active task by ID."""
    with _LOCK:
        return _ACTIVE_TASKS.get(session_id)


def get_all_active_tasks() -> List[TaskSession]:
    """Get all active tasks."""
    with _LOCK:
        return list(_ACTIVE_TASKS.values())


def get_current_active_task() -> Optional[TaskSession]:
    """
    Get the most recently active task.
    
    Returns the task with the latest last_active_at timestamp,
    or None if no active tasks exist.
    """
    with _LOCK:
        if not _ACTIVE_TASKS:
            return None
        return max(_ACTIVE_TASKS.values(), key=lambda t: t.last_active_at)


def cleanup_completed_tasks(max_age_days: int = 7):
    """
    Remove completed/failed/cancelled tasks older than max_age_days from disk.
    
    Active tasks are never cleaned up.
    """
    try:
        _ensure_task_dir()
        import time
        cutoff = time.time() - (max_age_days * 86400)
        
        for task_id in list_task_ids():
            session = load_task(task_id)
            if not session:
                continue
            
            # Skip active tasks
            if get_active_task(task_id):
                continue
            
            # Skip running/paused tasks
            if session.status in (TaskStatus.RUNNING, TaskStatus.PAUSED_APPROVAL,
                                 TaskStatus.PAUSED_2FA, TaskStatus.PAUSED_CAPTCHA,
                                 TaskStatus.PAUSED_PERMISSION, TaskStatus.PAUSED_INPUT):
                continue
            
            # Delete old completed/failed/cancelled tasks
            if session.completed_at and session.completed_at < cutoff:
                delete_task(task_id)
                logger.info("Cleaned up old task: %s", task_id)
    except Exception as exc:
        logger.error("Failed to cleanup tasks: %s", exc)


def find_incomplete_task_by_goal(normalized_goal: str) -> Optional[TaskSession]:
    """
    Search persisted tasks for an incomplete session matching the given normalized goal.

    An incomplete session is one whose status is RUNNING, PAUSED_APPROVAL,
    PAUSED_2FA, PAUSED_CAPTCHA, PAUSED_PERMISSION, or PAUSED_INPUT.
    COMPLETE, FAILED, CANCELLED, and TIMEOUT tasks are ignored.

    The most recently active incomplete session is returned when multiple match.

    Args:
        normalized_goal: Lower-cased, stripped goal string to match against.

    Returns:
        The most recent incomplete TaskSession for this goal, or None.
    """
    _INCOMPLETE = {
        TaskStatus.RUNNING,
        TaskStatus.PAUSED_APPROVAL,
        TaskStatus.PAUSED_2FA,
        TaskStatus.PAUSED_CAPTCHA,
        TaskStatus.PAUSED_PERMISSION,
        TaskStatus.PAUSED_INPUT,
    }
    candidates = []
    try:
        for task_id in list_task_ids():
            session = load_task(task_id)
            if not session:
                continue
            if session.status not in _INCOMPLETE:
                continue
            if session.normalized_goal == normalized_goal:
                candidates.append(session)
    except Exception as exc:
        logger.warning("find_incomplete_task_by_goal error: %s", exc)

    if not candidates:
        return None
    return max(candidates, key=lambda s: s.last_active_at)


def restore_active_tasks_from_disk():
    """
    Restore active tasks from disk on startup.
    
    Loads all tasks with RUNNING or PAUSED status into the active registry.
    """
    try:
        for task_id in list_task_ids():
            session = load_task(task_id)
            if not session:
                continue
            if session.status == TaskStatus.RUNNING:
                session.status = TaskStatus.FAILED
                session.completed_at = time.time()
                session.error_message = "Task interrupted by restart"
                save_task(session)
                logger.info("Marked interrupted task as failed on startup: %s", task_id)
                continue
            
            # Only restore tasks that were running or paused
            if session.status in (TaskStatus.PAUSED_APPROVAL,
                                 TaskStatus.PAUSED_2FA, TaskStatus.PAUSED_CAPTCHA,
                                 TaskStatus.PAUSED_PERMISSION, TaskStatus.PAUSED_INPUT):
                register_active_task(session)
                logger.info("Restored active task from disk: %s", task_id)
    except Exception as exc:
        logger.error("Failed to restore active tasks: %s", exc)
