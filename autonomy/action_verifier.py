"""
Action verifier — verify that actions had their expected effect.

Prevents retry loops by detecting when the same action fails repeatedly.
"""

import hashlib
import logging
import time
from dataclasses import dataclass, field
from typing import Dict, Any, Optional, Set, Tuple

logger = logging.getLogger("iris.autonomy.action_verifier")


@dataclass
class ActionSignature:
    """
    Unique signature for an action attempt.
    
    Combines action type, target, page fingerprint, and phase objective
    to detect when the same action is being retried in the same context.
    """
    action: str
    target: str
    page_url: str
    page_fingerprint: str
    phase_objective: str
    
    def to_key(self) -> str:
        """Generate a unique key for this signature."""
        parts = [
            self.action,
            self.target,
            self.page_url,
            self.page_fingerprint,
            self.phase_objective,
        ]
        combined = "|".join(p or "" for p in parts)
        return hashlib.md5(combined.encode()).hexdigest()


@dataclass
class LoopDetector:
    """
    Detects and breaks retry loops.
    
    Tracks action signatures and their attempt counts to prevent
    the same failing action from being retried indefinitely.
    """
    max_attempts: int = 3
    attempt_counts: Dict[str, int] = field(default_factory=dict)
    last_attempt_time: Dict[str, float] = field(default_factory=dict)
    timeout_seconds: float = 300.0  # 5 minutes
    
    def should_break_loop(self, signature: ActionSignature) -> Tuple[bool, Optional[str]]:
        """
        Check if this action should be blocked due to retry loop.
        
        Args:
            signature: Action signature to check
        
        Returns:
            (should_break, reason)
        """
        key = signature.to_key()
        
        # Check if we've exceeded max attempts
        attempts = self.attempt_counts.get(key, 0)
        if attempts >= self.max_attempts:
            return (
                True,
                f"Loop detected: {signature.action} '{signature.target}' failed {attempts} times on same page"
            )
        
        # Check if this signature is too old (stale)
        last_time = self.last_attempt_time.get(key)
        if last_time and (time.time() - last_time) > self.timeout_seconds:
            # Reset stale signature
            logger.debug("Resetting stale signature: %s", key[:8])
            self.attempt_counts[key] = 0
            self.last_attempt_time[key] = time.time()
        
        return (False, None)
    
    def record_attempt(self, signature: ActionSignature, success: bool):
        """
        Record an action attempt.
        
        Args:
            signature: Action signature
            success: Whether the action succeeded
        """
        key = signature.to_key()
        
        if success:
            # Success resets the counter
            if key in self.attempt_counts:
                logger.debug("Action succeeded, resetting counter: %s", key[:8])
                del self.attempt_counts[key]
                del self.last_attempt_time[key]
        else:
            # Failure increments the counter
            self.attempt_counts[key] = self.attempt_counts.get(key, 0) + 1
            self.last_attempt_time[key] = time.time()
            logger.debug(
                "Action failed, attempt %d/%d: %s",
                self.attempt_counts[key],
                self.max_attempts,
                key[:8]
            )
    
    def reset_session(self):
        """Reset all loop detection state."""
        self.attempt_counts.clear()
        self.last_attempt_time.clear()


def compute_page_fingerprint(page_url: str, page_title: str, visible_text: str) -> str:
    """
    Compute a fingerprint of the current page state.
    
    Args:
        page_url: Current URL
        page_title: Page title
        visible_text: Visible text (first 500 chars)
    
    Returns:
        MD5 hash of page state
    """
    # Normalize URL (remove query params and fragments for fingerprinting)
    from urllib.parse import urlparse
    parsed = urlparse(page_url)
    normalized_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}".rstrip("/")
    
    # Combine key page elements
    parts = [
        normalized_url,
        page_title[:100],
        visible_text[:500],
    ]
    combined = "|".join(parts)
    return hashlib.md5(combined.encode()).hexdigest()


def verify_action_effect(
    action: str,
    target: str,
    before_state: Dict[str, Any],
    after_state: Dict[str, Any],
    result: Dict[str, Any],
) -> Tuple[bool, Optional[str]]:
    """
    Verify that an action had its expected effect.
    
    Args:
        action: Action type
        target: Action target
        before_state: Browser state before action
        after_state: Browser state after action
        result: Action execution result
    
    Returns:
        (verified, failure_reason)
    """
    if not result.get("ok"):
        # Action already failed at execution level
        return (False, result.get("error", "Action execution failed"))
    
    if action == "navigate":
        return _verify_navigate(target, before_state, after_state)
    
    elif action == "click":
        return _verify_click(target, before_state, after_state)
    
    elif action == "fill":
        return _verify_fill(target, before_state, after_state, result)
    
    elif action == "submit":
        return _verify_submit(before_state, after_state)
    
    elif action == "wait":
        # Wait actions are self-verifying (timeout = failure)
        return (True, None)
    
    elif action in ("extract", "press_key", "done"):
        # These actions don't have verifiable effects
        return (True, None)
    
    else:
        logger.warning("Unknown action type for verification: %s", action)
        return (True, None)


def _verify_navigate(target: str, before: Dict[str, Any], after: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Verify navigation reached the target domain."""
    from urllib.parse import urlparse

    after_url = after.get("url", "")
    before_url = before.get("url", "")
    target_parsed = urlparse(target)
    after_parsed = urlparse(after_url)

    # If we're already on the target domain, navigation succeeded (redirect or already there)
    def _root_domain(netloc: str) -> str:
        parts = netloc.split(".")
        return ".".join(parts[-2:]) if len(parts) >= 2 else netloc

    if target_parsed.netloc:
        target_root = _root_domain(target_parsed.netloc)
        after_root = _root_domain(after_parsed.netloc)
        if target_root == after_root:
            return (True, None)
        return (False, f"Wrong domain: expected {target_root}, got {after_root}")

    # No target domain to check — just require URL changed
    if before_url == after_url:
        return (False, f"URL did not change: {after_url}")

    return (True, None)


def _verify_click(target: str, before: Dict[str, Any], after: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Verify click had some effect."""
    before_url = before.get("url", "")
    after_url = after.get("url", "")
    before_fp = before.get("fingerprint", "")
    after_fp = after.get("fingerprint", "")
    
    # Click should either change URL or change page content
    if before_url != after_url:
        logger.debug("Click verification: URL changed")
        return (True, None)
    
    if before_fp != after_fp:
        logger.debug("Click verification: page content changed")
        return (True, None)
    
    # No detectable change
    logger.warning("Click verification: no detectable effect")
    return (False, "Click had no detectable effect (URL and content unchanged)")


def _verify_fill(target: str, before: Dict[str, Any], after: Dict[str, Any], result: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Verify fill succeeded."""
    # If executor reported success, trust it
    # (We can't easily verify input values from outside the page)
    if result.get("ok"):
        return (True, None)
    
    return (False, "Fill reported failure")


def _verify_submit(before: Dict[str, Any], after: Dict[str, Any]) -> Tuple[bool, Optional[str]]:
    """Verify submit had an effect."""
    before_url = before.get("url", "")
    after_url = after.get("url", "")
    before_fp = before.get("fingerprint", "")
    after_fp = after.get("fingerprint", "")
    
    # Submit should change URL or page content
    if before_url != after_url:
        logger.debug("Submit verification: URL changed")
        return (True, None)
    
    if before_fp != after_fp:
        logger.debug("Submit verification: page content changed")
        return (True, None)
    
    logger.warning("Submit verification: no detectable effect")
    return (False, "Submit had no detectable effect")
