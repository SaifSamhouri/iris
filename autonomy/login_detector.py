"""
Login page detector — identifies login forms in the current browser page.
"""

import logging
import re
from typing import Dict, Optional

logger = logging.getLogger("iris.autonomy.login_detector")

_LOGIN_URL_RE = re.compile(
    r'/(login|signin|sign-in|log-in|auth|sso|saml|cas|account/login|session/new)',
    re.I,
)
_LOGIN_TITLE_RE = re.compile(
    r'\b(log\s*in|sign\s*in|sign\s*on|authenticate|login)\b',
    re.I,
)

# Common selectors for login fields — tried in order
_USERNAME_SELECTORS = [
    'input[name="identifier"]',       # Okta
    'input[name="loginfmt"]',         # Microsoft SSO
    'input[type="email"]',
    'input[name="email"]',
    'input[name="username"]',
    'input[name="user"]',
    'input[name="login"]',
    'input[id*="email"]',
    'input[id*="username"]',
    'input[id*="user"]',
    'input[id*="identifier"]',
    'input[autocomplete="username"]',
    'input[autocomplete="email"]',
]

_PASSWORD_SELECTORS = [
    'input[type="password"]',
    'input[name="password"]',
    'input[name="passwd"]',
    'input[id*="password"]',
    'input[id*="passwd"]',
]

_SUBMIT_SELECTORS = [
    'input[type="submit"][value="Next"]',   # Okta step 1
    'input[type="submit"][value="Verify"]', # Okta step 2 (input variant)
    'button:has-text("Verify")',            # Okta step 2 (button variant)
    'input[type="submit"][value="Sign in"]',
    'button[type="submit"]',
    'input[type="submit"]',
    'button:has-text("Next")',
    'button:has-text("Log in")',
    'button:has-text("Sign in")',
    'button:has-text("Sign In")',
    'button:has-text("Login")',
    'button:has-text("Continue")',
    'button:has-text("Submit")',
    '[data-testid*="login"]',
    '[id*="login-button"]',
    '[id*="signin-button"]',
]


_OTP_URL_RE = re.compile(
    r'/(mfa|otp|2fa|two-factor|verify|challenge|duo|totp|sms|code)',
    re.I,
)
_OTP_TEXT_RE = re.compile(
    r'\b(verification code|security code|one.time|authenticat|enter.*code|sms code|text.*code|duo|sent.*code)\b',
    re.I,
)

_OTP_SELECTORS = [
    'input[name="otp"]',
    'input[name="code"]',
    'input[name="token"]',
    'input[name="passcode"]',
    'input[name="verificationCode"]',
    'input[id*="otp"]',
    'input[id*="code"]',
    'input[id*="token"]',
    'input[autocomplete="one-time-code"]',
    'input[inputmode="numeric"]',
    'input[type="tel"]',
]


def is_otp_page(url: str, title: str, visible_text: str) -> bool:
    """Detect if the current page is an MFA/OTP/2FA step."""
    if _OTP_URL_RE.search(url or ""):
        return True
    if _OTP_TEXT_RE.search(title or ""):
        return True
    return bool(_OTP_TEXT_RE.search((visible_text or "")[:1000]))


def get_otp_field(page) -> Optional[str]:
    """Return the CSS selector for the OTP input field, or None."""
    for sel in _OTP_SELECTORS:
        try:
            if page.locator(sel).count() > 0:
                return sel
        except Exception:
            continue
    return None


def is_login_page(url: str, title: str, visible_text: str) -> bool:
    """
    Detect if the current page is a login page.

    Args:
        url: Current page URL
        title: Page title
        visible_text: Visible page text (first 1000 chars is enough)

    Returns:
        True if this looks like a login page
    """
    if _LOGIN_URL_RE.search(url or ""):
        return True

    if _LOGIN_TITLE_RE.search(title or ""):
        return True

    text = (visible_text or "")[:1000].lower()
    has_password_hint = "password" in text
    has_login_hint = any(w in text for w in ("log in", "sign in", "sign on", "username", "email address"))

    return has_password_hint and has_login_hint


def _first_visible(page, selectors: list) -> Optional[str]:
    """
    Return the first selector from the list that matches a visible element.

    Falls back to the first selector that exists in the DOM at all (visible
    check failed or not supported).  Returns None if nothing is found.
    """
    dom_fallback = None
    for sel in selectors:
        try:
            loc = page.locator(sel)
            if loc.count() == 0:
                continue
            # Prefer a visible match
            if loc.first.is_visible():
                return sel
            # Exists but not visible — keep as fallback
            if dom_fallback is None:
                dom_fallback = sel
        except Exception:
            continue
    return dom_fallback


def get_login_fields(page) -> Dict[str, Optional[str]]:
    """
    Find login form field selectors on the current page.

    Returns partial results — callers must decide what to do when password
    is absent (e.g. multi-step Okta flow where only the identifier shows first).

    Args:
        page: Playwright Page object

    Returns:
        Dict with keys: username_selector, password_selector, submit_selector
        Values are CSS selectors or None if not found.
    """
    result = {
        "username_selector": None,
        "password_selector": None,
        "submit_selector": None,
    }

    try:
        # Scan all three field types regardless of which were found
        result["password_selector"] = _first_visible(page, _PASSWORD_SELECTORS)
        result["username_selector"] = _first_visible(page, _USERNAME_SELECTORS)
        result["submit_selector"]   = _first_visible(page, _SUBMIT_SELECTORS)

        logger.debug(
            "get_login_fields: username=%s  password=%s  submit=%s",
            result["username_selector"],
            result["password_selector"],
            result["submit_selector"],
        )

    except Exception as exc:
        logger.warning("get_login_fields error: %s", exc)

    return result
