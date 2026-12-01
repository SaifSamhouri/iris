"""
Browser backend selection and unified interface.

Chooses between Playwright, existing Chrome adapter, and native UI fallback.
"""

import logging
from typing import Any, Dict, Optional
from enum import Enum

from autonomy.task_models import BackendType

logger = logging.getLogger("iris.autonomy.backends")


class BrowserBackend(Enum):
    """Available browser automation backends."""
    PLAYWRIGHT = "playwright"
    CHROME_ADAPTER = "chrome_adapter"
    NATIVE_UI = "native_ui"


def select_backend_for_task(
    target_sites: list,
    target_apps: list,
    user_preference: Optional[BackendType] = None,
) -> BrowserBackend:
    """
    Select the best browser backend for a task.
    
    Args:
        target_sites: List of target websites
        target_apps: List of target applications
        user_preference: Optional user-specified backend preference
    
    Returns:
        Selected BrowserBackend
    """
    # User preference overrides
    if user_preference == BackendType.PLAYWRIGHT:
        logger.info("Using Playwright backend (user preference)")
        return BrowserBackend.PLAYWRIGHT
    
    if user_preference == BackendType.NATIVE_UI:
        logger.info("Using native UI backend (user preference)")
        return BrowserBackend.NATIVE_UI
    
    # If target is web-based, prefer Playwright
    if target_sites:
        logger.info("Using Playwright backend (web targets detected)")
        return BrowserBackend.PLAYWRIGHT
    
    # If target is a native app, use native UI
    if target_apps and not any(app.lower() in ["chrome", "safari", "firefox"] for app in target_apps):
        logger.info("Using native UI backend (native app detected)")
        return BrowserBackend.NATIVE_UI
    
    # Default to Playwright for browser-based tasks
    logger.info("Using Playwright backend (default for web tasks)")
    return BrowserBackend.PLAYWRIGHT


def execute_browser_action(
    backend: BrowserBackend,
    action: str,
    target: str,
    context: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Execute a browser action using the specified backend.
    
    Args:
        backend: Backend to use
        action: Action type (navigate, click, fill, etc.)
        target: Action target
        context: Additional context
    
    Returns:
        Result dict with ok, result/error
    """
    if backend == BrowserBackend.PLAYWRIGHT:
        return _execute_playwright_action(action, target, context)
    
    elif backend == BrowserBackend.CHROME_ADAPTER:
        return _execute_chrome_adapter_action(action, target, context)
    
    elif backend == BrowserBackend.NATIVE_UI:
        return _execute_native_ui_action(action, target, context)
    
    else:
        return {"ok": False, "error": f"Unknown backend: {backend}"}


def _execute_playwright_action(action: str, target: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Execute action using Playwright backend."""
    try:
        from autonomy.browser_executor import BrowserExecutor
        
        # Get or create executor
        executor = BrowserExecutor(headless=context.get("headless", False))
        
        if action == "navigate":
            return executor.navigate(target)
        
        elif action == "click":
            return executor.click(target, context=context)
        
        elif action == "fill":
            return executor.fill(target, context=context)
        
        elif action == "press_key":
            return executor.press_key(target)
        
        elif action == "wait":
            timeout = context.get("timeout", 10000)
            return executor.wait_for(target, timeout=timeout)
        
        elif action == "extract":
            return executor.extract(target)
        
        elif action == "submit":
            return executor.submit(target if target else None)
        
        elif action == "done":
            return {"ok": True, "result": "Phase complete"}
        
        else:
            return {"ok": False, "error": f"Unknown action: {action}"}
    
    except Exception as exc:
        logger.error("Playwright action failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _execute_chrome_adapter_action(action: str, target: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Execute action using existing Chrome adapter (AppleScript + JS)."""
    try:
        from capabilities.apps.chrome_adapter import (
            chrome_navigate,
            chrome_click_text,
            chrome_fill_input,
            chrome_get_page_text,
        )
        
        if action == "navigate":
            chrome_navigate(target)
            return {"ok": True, "url": target}
        
        elif action == "click":
            result = chrome_click_text(target)
            return {"ok": result.get("ok", False), "result": result.get("result")}
        
        elif action == "fill":
            value = context.get("value", "")
            result = chrome_fill_input(target, value)
            return {"ok": result.get("ok", False), "result": result.get("result")}
        
        elif action == "extract":
            if target == "text":
                result = chrome_get_page_text()
                return {"ok": result.get("ok", False), "text": result.get("result")}
            return {"ok": False, "error": "Chrome adapter only supports text extraction"}
        
        else:
            return {"ok": False, "error": f"Chrome adapter does not support action: {action}"}
    
    except Exception as exc:
        logger.error("Chrome adapter action failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def _execute_native_ui_action(action: str, target: str, context: Dict[str, Any]) -> Dict[str, Any]:
    """Execute action using native UI fallback (screen control)."""
    try:
        from capabilities.screen_control import click_element, type_text, press_key
        
        if action == "click":
            result = click_element(target)
            return {"ok": result.get("ok", False), "result": result.get("result")}
        
        elif action == "fill":
            value = context.get("value", "")
            # Click field first, then type
            click_result = click_element(target)
            if not click_result.get("ok"):
                return click_result
            type_result = type_text(value)
            return {"ok": type_result.get("ok", False), "result": type_result.get("result")}
        
        elif action == "press_key":
            result = press_key(target)
            return {"ok": result.get("ok", False), "result": result.get("result")}
        
        else:
            return {"ok": False, "error": f"Native UI does not support action: {action}"}
    
    except Exception as exc:
        logger.error("Native UI action failed: %s", exc)
        return {"ok": False, "error": str(exc)}


def get_browser_state(backend: BrowserBackend) -> Dict[str, Any]:
    """
    Get current browser state from the specified backend.
    
    Args:
        backend: Backend to query
    
    Returns:
        State dict
    """
    if backend == BrowserBackend.PLAYWRIGHT:
        try:
            from autonomy.browser_executor import BrowserExecutor
            executor = BrowserExecutor()
            return executor.get_state()
        except Exception as exc:
            logger.warning("Failed to get Playwright state: %s", exc)
            return {}
    
    elif backend == BrowserBackend.CHROME_ADAPTER:
        try:
            from capabilities.apps.chrome_adapter import chrome_get_page_text, chrome_get_page_url
            text_result = chrome_get_page_text()
            url_result = chrome_get_page_url()
            return {
                "url": url_result.get("result") if url_result.get("ok") else None,
                "visible_text": text_result.get("result") if text_result.get("ok") else None,
            }
        except Exception as exc:
            logger.warning("Failed to get Chrome adapter state: %s", exc)
            return {}
    
    else:
        return {}
