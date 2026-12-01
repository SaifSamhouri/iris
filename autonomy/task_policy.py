"""
Task policy — approval gates, risk classification, and action validation.
"""

import logging
from typing import Optional

from autonomy.task_models import TaskStep, RiskLevel

logger = logging.getLogger("iris.autonomy.policy")

# Actions that always require approval regardless of risk level
_ALWAYS_APPROVE_ACTIONS = {
    "submit",
    "purchase",
    "delete",
    "send",
    "post",
    "publish",
}

# Sensitive targets that require approval
_SENSITIVE_TARGET_PATTERNS = [
    "submit",
    "send",
    "delete",
    "purchase",
    "buy",
    "pay",
    "confirm",
    "post",
    "publish",
    "share",
]


def requires_approval(step: TaskStep) -> bool:
    """
    Determine if a step requires user approval before execution.
    
    Args:
        step: Task step to evaluate
    
    Returns:
        True if approval is required, False otherwise
    """
    # Explicit approval flag
    if step.requires_approval:
        return True
    
    # High or critical risk always requires approval
    if step.risk_level in (RiskLevel.HIGH, RiskLevel.CRITICAL):
        return True
    
    # Certain actions always require approval
    if step.action.lower() in _ALWAYS_APPROVE_ACTIONS:
        return True
    
    # Check target for sensitive patterns
    target_lower = (step.target or "").lower()
    if any(pattern in target_lower for pattern in _SENSITIVE_TARGET_PATTERNS):
        return True
    
    return False


def classify_action_risk(action: str, target: str, context: dict) -> RiskLevel:
    """
    Classify the risk level of an action.
    
    Args:
        action: Action type
        target: Action target
        context: Additional context
    
    Returns:
        RiskLevel classification
    """
    action_lower = action.lower()
    target_lower = target.lower()
    
    # Critical risk actions
    if action_lower in ("delete", "purchase"):
        return RiskLevel.CRITICAL
    
    # High risk actions
    if action_lower in ("submit", "send", "post", "publish"):
        return RiskLevel.HIGH
    
    # Medium risk actions
    if action_lower in ("fill", "click"):
        # Check target for sensitive patterns
        if any(p in target_lower for p in ("submit", "send", "delete", "purchase", "buy", "pay")):
            return RiskLevel.HIGH
        if any(p in target_lower for p in ("button", "form", "input")):
            return RiskLevel.MEDIUM
        return RiskLevel.LOW
    
    # Safe actions
    if action_lower in ("navigate", "wait", "extract", "press_key"):
        return RiskLevel.SAFE
    
    # Default to low risk
    return RiskLevel.LOW


def validate_credential_use(
    service: str,
    target_url: Optional[str] = None,
    known_safe_domains: Optional[list] = None,
) -> tuple[bool, Optional[str]]:
    """
    Validate whether credentials should be used for a service/site.
    
    Args:
        service: Service name or domain
        target_url: Current URL where credentials will be used
        known_safe_domains: List of known safe domains for this service
    
    Returns:
        (is_valid, error_message)
    """
    if not service:
        return False, "No service specified"
    
    # If no URL provided, assume valid (will be checked at execution)
    if not target_url:
        return True, None
    
    # If known safe domains provided, validate URL matches
    if known_safe_domains:
        from urllib.parse import urlparse
        try:
            parsed = urlparse(target_url)
            domain = parsed.netloc.lower()
            
            # Check if domain matches any known safe domain
            for safe_domain in known_safe_domains:
                if domain == safe_domain.lower() or domain.endswith(f".{safe_domain.lower()}"):
                    return True, None
            
            # URL doesn't match known safe domains
            return False, f"URL {target_url} does not match known safe domains for {service}"
        
        except Exception as exc:
            return False, f"Invalid URL: {exc}"
    
    # No known domains to validate against, assume valid
    return True, None


def should_pause_for_blocked_state(observation: str) -> Optional[str]:
    """
    Check if observation indicates a blocked state requiring user intervention.
    
    Args:
        observation: Current observation text
    
    Returns:
        Blocked state type if detected, None otherwise
    """
    obs_lower = observation.lower()
    
    # 2FA detection
    if any(p in obs_lower for p in [
        "verification code", "authenticator", "2-step", "two-factor", "two factor",
        "enter the code", "check your phone", "security code", "one-time", "otp",
    ]):
        return "2fa_required"
    
    # CAPTCHA detection
    if any(p in obs_lower for p in [
        "captcha", "verify you're human", "verify you are human",
        "i'm not a robot", "i am not a robot", "recaptcha",
    ]):
        return "captcha_required"
    
    # Permission detection
    if any(p in obs_lower for p in [
        "wants to access", "would like to access",
        "accessibility permission", "screen recording permission",
        "grant access", "allow access", "permission denied",
    ]):
        return "permission_required"
    
    # Login/credential issues
    if any(p in obs_lower for p in [
        "incorrect password", "wrong password", "invalid credentials",
        "account not found", "sign in to continue", "please sign in",
    ]):
        return "login_required"
    
    return None
