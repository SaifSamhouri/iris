"""Central registry for long-running background tasks."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import threading
from typing import Callable, Dict, Optional


@dataclass
class ManagedTask:
    name: str
    thread: threading.Thread
    stop_event: Optional[threading.Event]


class TaskManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tasks: Dict[str, ManagedTask] = {}
        self._logger = logging.getLogger("iris.task_manager")

    def start_loop(self, name: str, target: Callable[[threading.Event], None], *, daemon: bool = True) -> bool:
        """Start a named loop task. Returns False if already running."""
        with self._lock:
            existing = self._tasks.get(name)
            if existing and existing.thread.is_alive():
                self._logger.info("Task '%s' already running", name)
                return False
            stop_event = threading.Event()
            thread = threading.Thread(target=target, args=(stop_event,), daemon=daemon)
            self._tasks[name] = ManagedTask(name=name, thread=thread, stop_event=stop_event)
        thread.start()
        self._logger.info("Task '%s' started", name)
        return True

    def stop_task(self, name: str, timeout: float = 1.0) -> bool:
        """Stop a named task if it exists."""
        with self._lock:
            task = self._tasks.get(name)
        if not task:
            self._logger.info("Task '%s' not found", name)
            return False
        if task.stop_event:
            task.stop_event.set()
        task.thread.join(timeout=timeout)
        with self._lock:
            self._tasks.pop(name, None)
        self._logger.info("Task '%s' stopped", name)
        return True

    def stop_all(self, timeout: float = 1.0) -> None:
        """Stop all running tasks."""
        with self._lock:
            tasks = list(self._tasks.values())
        if not tasks:
            self._logger.info("No tasks to stop")
            return
        for task in tasks:
            if task.stop_event:
                task.stop_event.set()
        for task in tasks:
            task.thread.join(timeout=timeout)
            self._logger.info("Task '%s' stopped", task.name)

    def is_running(self, name: str) -> bool:
        with self._lock:
            task = self._tasks.get(name)
        return bool(task and task.thread.is_alive())


TASK_MANAGER = TaskManager()
