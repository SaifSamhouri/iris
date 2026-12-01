"""
Iris Autonomous Task System

First-class autonomy subsystem for persistent, multi-step computer tasks.
"""

from autonomy.task_controller import TaskController
from autonomy.task_models import TaskSession, TaskStatus, PendingApproval, BackendType
from autonomy.task_executor import TaskExecutor
from autonomy.browser_executor import BrowserExecutor
from autonomy.browser_backends import BrowserBackend, select_backend_for_task
from autonomy.playwright_session import PlaywrightSession, start_global_session, stop_global_session
from autonomy.observer import Observation, SurfaceType, ObservationQuality, observe_browser_state, observe_native_app_state
from autonomy.observation_cache import cache_observation, get_cached_observation, invalidate_cache
from autonomy.vision_bridge import analyze_screenshot, should_use_vision

__all__ = [
    "TaskController",
    "TaskSession",
    "TaskStatus",
    "PendingApproval",
    "BackendType",
    "TaskExecutor",
    "BrowserExecutor",
    "BrowserBackend",
    "select_backend_for_task",
    "PlaywrightSession",
    "start_global_session",
    "stop_global_session",
    "Observation",
    "SurfaceType",
    "ObservationQuality",
    "observe_browser_state",
    "observe_native_app_state",
    "cache_observation",
    "get_cached_observation",
    "invalidate_cache",
    "analyze_screenshot",
    "should_use_vision",
]
