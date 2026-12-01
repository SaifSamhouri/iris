"""
Action validator — enforces typed action contract.

Validates that actions from the planner conform to the typed schema.
"""

import logging
import re
from typing import Dict, Any, Optional, Tuple

logger = logging.getLogger("iris.autonomy.action_validator")


def validate_action(action: str, target: str, context: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """
    Validate that an action conforms to the typed contract.
    
    Args:
        action: Action type
        target: Action target
        context: Action context
    
    Returns:
        (is_valid, error_message)
    """
    if action == "navigate":
        return _validate_navigate(target)
    
    elif action == "click":
        return _validate_click(target, context)
    
    elif action == "fill":
        return _validate_fill(target, context)
    
    elif action == "press_key":
        return _validate_press_key(target)
    
    elif action == "wait":
        return _validate_wait(target)
    
    elif action == "extract":
        return _validate_extract(target)
    
    elif action == "submit":
        return _validate_submit(target)
    
    elif action == "done":
        return (True, None)
    
    else:
        return (False, f"Unknown action type: {action}")


def _validate_navigate(target: str) -> Tuple[bool, Optional[str]]:
    """Validate navigate action."""
    if not target:
        return (False, "navigate: target cannot be empty")
    
    # Must be a concrete URL
    if not target.startswith(("http://", "https://")):
        # Allow bare domains that will be normalized
        if not re.match(r"^[a-z0-9][a-z0-9-]*\.[a-z]{2,}", target, re.I):
            return (False, f"navigate: target must be a concrete URL, got: {target}")
    
    return (True, None)


def _validate_click(target: str, context: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Validate click action."""
    if not target:
        # Allow empty target when element_index is provided — executor resolves it
        if context.get("element_index") is not None:
            return (True, None)
        return (False, "click: target cannot be empty")
    
    # Target should be a CSS selector
    # Common CSS selector patterns: #id, .class, [attr], tag, tag.class, etc.
    is_selector = (
        target.startswith(("#", ".", "["))
        or re.match(r"^[a-z][a-z0-9-]*", target, re.I)  # Tag name
    )
    
    if not is_selector:
        # Check if fallback_text is provided
        if not context.get("fallback_text"):
            logger.warning(
                "click: target '%s' doesn't look like a CSS selector and no fallback_text provided",
                target
            )
    
    return (True, None)


def _validate_fill(target: str, context: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Validate fill action."""
    if not target:
        return (False, "fill: target cannot be empty")
    
    # Target should be a CSS selector
    is_selector = (
        target.startswith(("#", ".", "["))
        or re.match(r"^[a-z][a-z0-9-]*", target, re.I)
    )
    
    if not is_selector:
        logger.warning("fill: target '%s' doesn't look like a CSS selector", target)
    
    # Value must be in context
    if "value" not in context:
        return (False, "fill: context must contain 'value' key")
    
    return (True, None)


def _validate_press_key(target: str) -> Tuple[bool, Optional[str]]:
    """Validate press_key action."""
    if not target:
        return (False, "press_key: target cannot be empty")
    
    # Common key names
    valid_keys = {
        "Enter", "Tab", "Escape", "Backspace", "Delete", "ArrowUp", "ArrowDown",
        "ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown", "Space"
    }
    
    if target not in valid_keys and len(target) > 1:
        logger.warning("press_key: unusual key name '%s'", target)
    
    return (True, None)


def _validate_wait(target: str) -> Tuple[bool, Optional[str]]:
    """Validate wait action."""
    if not target:
        return (False, "wait: target cannot be empty")
    
    # Valid wait kinds
    valid_kinds = {"load", "networkidle"}
    
    # Check for prefixed waits
    if ":" in target:
        kind, value = target.split(":", 1)
        if kind not in {"selector", "text", "url"}:
            return (False, f"wait: invalid kind '{kind}', must be selector|text|url")
        if not value:
            return (False, f"wait: {kind} requires a value")
    elif target not in valid_kinds:
        return (False, f"wait: target must be load|networkidle|selector:...|text:...|url:...")
    
    return (True, None)


def _validate_extract(target: str) -> Tuple[bool, Optional[str]]:
    """Validate extract action."""
    if not target:
        return (False, "extract: target cannot be empty")
    
    # Valid extract kinds
    valid_kinds = {"url", "title", "text", "links", "forms", "all"}
    
    if target not in valid_kinds:
        # Assume it's a custom CSS selector
        logger.debug("extract: using custom selector '%s'", target)
    
    return (True, None)


def _validate_submit(target: str) -> Tuple[bool, Optional[str]]:
    """Validate submit action."""
    # Target is optional (empty string is valid)
    return (True, None)
