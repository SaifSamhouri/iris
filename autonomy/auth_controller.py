"""
AuthController — owns the complete authentication flow.

Uses a finite state machine with provider-aware playbooks.
The general planner hands off to this controller when auth is needed;
it does not participate again until AuthController returns SUCCESS or BLOCKED_MFA.
"""

import logging
import time
from enum import Enum
from typing import List, Optional
from urllib.parse import urlparse

logger = logging.getLogger("iris.autonomy.auth_controller")


# ──────────────────────────────────────────────────────────────────────────────
# State machine
# ──────────────────────────────────────────────────────────────────────────────

class AuthState(Enum):
    IDLE               = "idle"
    DETECT_ENTRY       = "detect_entry"      # Click Login CTA if no form visible yet
    FILL_IDENTIFIER    = "fill_identifier"   # Enter username/email
    CLICK_NEXT         = "click_next"        # Click Next/Continue
    DETECT_METHOD      = "detect_method"     # Okta method chooser check
    FILL_PASSWORD      = "fill_password"     # Enter password
    SUBMIT             = "submit"            # Click Verify/Sign In
    POST_LOGIN_RETURN  = "post_login_return" # Navigate to destination, dismiss popups
    SUCCESS            = "success"
    BLOCKED_MFA        = "blocked_mfa"
    FAILED             = "failed"


class AuthResult:
    def __init__(self, success: bool, state: AuthState, message: str):
        self.success = success
        self.state   = state
        self.message = message

    def __bool__(self):
        return self.success


# ──────────────────────────────────────────────────────────────────────────────
# Provider playbooks
# ──────────────────────────────────────────────────────────────────────────────

class OktaPlaybook:
    """Selectors for Okta-hosted login flows (e.g. auth.msu.edu)."""

    IDENTIFIER_SELECTORS = [
        'input[name="identifier"]',
        'input[id="okta-signin-username"]',
        'input[autocomplete="username"]',
        'input[type="email"]',
        'input[name="email"]',
        'input[name="username"]',
        'input[autocomplete="email"]',
    ]

    NEXT_SELECTORS = [
        'input[type="submit"][value="Next"]',
        'button:has-text("Next")',
        'button[type="submit"]',
        'input[type="submit"]',
        'button:has-text("Continue")',
    ]

    METHOD_CHOOSER_SELECTORS = [
        '[data-se="factor-row-password"]',
        '[data-se="password"]',
        'a[href*="password"]',
        'button:has-text("Password")',
        'a:has-text("Password")',
        'button:has-text("Use password")',
        'button:has-text("Verify with password")',
        'li:has-text("Password") button',
        'li:has-text("Password") a',
        'div:has-text("Password") button',
    ]

    PASSWORD_SELECTORS = [
        'input[type="password"]',
        'input[name="credentials.passcode"]',
        'input[id="okta-signin-password"]',
        'input[name="password"]',
        'input[id*="password"]',
        'input[autocomplete="current-password"]',
    ]

    SUBMIT_SELECTORS = [
        'input[type="submit"][value="Verify"]',
        'button:has-text("Verify")',
        'input[type="submit"][value="Sign in"]',
        'button:has-text("Sign in")',
        'button:has-text("Sign In")',
        'button[type="submit"]',
        'input[type="submit"]',
        'button:has-text("Log in")',
        'button:has-text("Submit")',
    ]

    ERROR_PATTERNS = [
        "there is no account with the username",
        "invalid username or password",
        "this field cannot be left blank",
        "unable to sign in",
        "your account was locked",
        "incorrect username or password",
    ]

    @classmethod
    def matches(cls, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        # Exclude known non-Okta providers that also use auth/login subdomains
        _not_okta = (
            "google.com", "microsoft.com", "microsoftonline.com",
            "live.com", "github.com", "linkedin.com",
        )
        if any(h in host for h in _not_okta):
            return False
        return (
            "okta.com" in host
            or host.startswith("auth.")
            or host.startswith("login.")
            or host.startswith("sso.")
            or "okta" in host
        )


class GenericLoginPlaybook:
    """Fallback selectors for standard single-page username/password forms."""

    IDENTIFIER_SELECTORS = [
        'input[type="email"]',
        'input[name="email"]',
        'input[name="username"]',
        'input[name="user"]',
        'input[name="login"]',
        'input[id*="email"]',
        'input[id*="username"]',
        'input[autocomplete="username"]',
        'input[autocomplete="email"]',
    ]

    NEXT_SELECTORS = None  # Single-page forms don't have a Next step

    METHOD_CHOOSER_SELECTORS = []

    PASSWORD_SELECTORS = [
        'input[type="password"]',
        'input[name="password"]',
        'input[name="passwd"]',
        'input[id*="password"]',
        'input[autocomplete="current-password"]',
    ]

    SUBMIT_SELECTORS = [
        'button[type="submit"]',
        'input[type="submit"]',
        'button:has-text("Sign in")',
        'button:has-text("Sign In")',
        'button:has-text("Log in")',
        'button:has-text("Log In")',
        'button:has-text("Login")',
        'button:has-text("Continue")',
        'button:has-text("Submit")',
    ]

    ERROR_PATTERNS = [
        "invalid username or password",
        "incorrect password",
        "login failed",
        "authentication failed",
    ]

    @classmethod
    def matches(cls, url: str) -> bool:
        return True  # Fallback — always matches


class GooglePlaybook:
    """Selectors for Google Sign-In (accounts.google.com)."""

    IDENTIFIER_SELECTORS = [
        'input[type="email"]',
        'input[name="identifier"]',
        'input[autocomplete="username"]',
        'input[autocomplete="email"]',
    ]

    NEXT_SELECTORS = [
        '#identifierNext button',
        '#identifierNext',
        'button:has-text("Next")',
        'button[type="submit"]',
    ]

    METHOD_CHOOSER_SELECTORS = []  # Google uses a separate password page, not a chooser

    PASSWORD_SELECTORS = [
        'input[type="password"]',
        'input[name="Passwd"]',
        'input[autocomplete="current-password"]',
    ]

    SUBMIT_SELECTORS = [
        '#passwordNext button',
        '#passwordNext',
        'button:has-text("Next")',
        'button[type="submit"]',
    ]

    ERROR_PATTERNS = [
        "couldn't find your google account",
        "wrong password",
        "that password is incorrect",
        "too many failed attempts",
    ]

    @classmethod
    def matches(cls, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        return "accounts.google.com" in host


class MicrosoftPlaybook:
    """Selectors for Microsoft Sign-In (login.microsoftonline.com / login.live.com)."""

    IDENTIFIER_SELECTORS = [
        'input[name="loginfmt"]',
        'input[type="email"]',
        'input[name="username"]',
        'input[autocomplete="username"]',
        'input[autocomplete="email"]',
    ]

    NEXT_SELECTORS = [
        'input[type="submit"][value="Next"]',
        '#idSIButton9',
        'button:has-text("Next")',
        'button[type="submit"]',
    ]

    METHOD_CHOOSER_SELECTORS = [
        'div[data-value="PhoneAppNotification"]',  # Authenticator app option
        'div[data-value="OneWaySMS"]',
        'a:has-text("Use a different verification option")',
        'a:has-text("Use your password")',
    ]

    PASSWORD_SELECTORS = [
        'input[name="passwd"]',
        'input[name="password"]',
        'input[type="password"]',
        'input[autocomplete="current-password"]',
    ]

    SUBMIT_SELECTORS = [
        'input[type="submit"][value="Sign in"]',
        '#idSIButton9',
        'button:has-text("Sign in")',
        'button[type="submit"]',
    ]

    ERROR_PATTERNS = [
        "that microsoft account doesn't exist",
        "your account or password is incorrect",
        "account has been locked",
        "incorrect password",
    ]

    @classmethod
    def matches(cls, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        return (
            "login.microsoftonline.com" in host
            or "login.live.com" in host
            or "login.microsoft.com" in host
            or "account.microsoft.com" in host
        )


class GitHubPlaybook:
    """Selectors for GitHub login (github.com/login) — single-page form."""

    IDENTIFIER_SELECTORS = [
        'input[name="login"]',
        'input[id="login_field"]',
        'input[autocomplete="username"]',
        'input[type="email"]',
    ]

    NEXT_SELECTORS = None  # Single-page form — no Next step

    METHOD_CHOOSER_SELECTORS = []

    PASSWORD_SELECTORS = [
        'input[name="password"]',
        'input[id="password"]',
        'input[type="password"]',
        'input[autocomplete="current-password"]',
    ]

    SUBMIT_SELECTORS = [
        'input[type="submit"][value="Sign in"]',
        'input[name="commit"]',
        'button[type="submit"]',
        'button:has-text("Sign in")',
    ]

    ERROR_PATTERNS = [
        "incorrect username or password",
        "too many failed login attempts",
        "your account has been locked",
    ]

    @classmethod
    def matches(cls, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        return host in ("github.com", "www.github.com")


class LinkedInPlaybook:
    """Selectors for LinkedIn login — single-page form."""

    IDENTIFIER_SELECTORS = [
        'input[name="session_key"]',
        'input[id="username"]',
        'input[autocomplete="username"]',
        'input[type="email"]',
    ]

    NEXT_SELECTORS = None  # Single-page form

    METHOD_CHOOSER_SELECTORS = []

    PASSWORD_SELECTORS = [
        'input[name="session_password"]',
        'input[id="password"]',
        'input[type="password"]',
        'input[autocomplete="current-password"]',
    ]

    SUBMIT_SELECTORS = [
        'button[type="submit"]',
        'button[data-litms-control-urn*="sign-in"]',
        'button:has-text("Sign in")',
    ]

    ERROR_PATTERNS = [
        "that's not the right password",
        "email address isn't linked",
        "account doesn't exist",
        "too many attempts",
    ]

    @classmethod
    def matches(cls, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        return "linkedin.com" in host


# Ordered from most specific to most general — first match wins
_PLAYBOOK_REGISTRY = [
    OktaPlaybook,
    GooglePlaybook,
    MicrosoftPlaybook,
    GitHubPlaybook,
    LinkedInPlaybook,
    GenericLoginPlaybook,  # Always matches — must be last
]


def _select_playbook(url: str):
    """
    Return the best playbook for the given URL.
    Tries each playbook's matches() in order; GenericLoginPlaybook is the fallback.
    """
    for playbook in _PLAYBOOK_REGISTRY:
        if playbook.matches(url):
            return playbook
    return GenericLoginPlaybook


# ──────────────────────────────────────────────────────────────────────────────
# Auth controller
# ──────────────────────────────────────────────────────────────────────────────

class AuthController:
    """
    Runs the full authentication flow as a synchronous state machine.

    Usage:
        result = controller.run(page, current_url, destination_url)
        if result.success:
            ...
        elif result.state == AuthState.BLOCKED_MFA:
            # Ask user for code
    """

    MAX_RETRIES_PER_STATE         = 3
    MAX_RETRIES_DETECT_ENTRY      = 6  # More patience while D2L redirects through loginh
    STEP_DELAY            = 0.5   # seconds between state actions
    FIELD_WAIT_TIMEOUT    = 8000  # ms to wait for a field to appear
    MAX_TRANSITIONS       = 24    # hard cap — prevents infinite loops

    def __init__(self):
        self.state: AuthState = AuthState.IDLE
        self._attempts: dict  = {}

    # ── Public entry point ────────────────────────────────────────────────────

    def run(self, page, initial_url: str, destination: Optional[str] = None) -> AuthResult:
        """
        Execute the complete auth flow, blocking until terminal state.

        Args:
            page:         Playwright Page object
            initial_url:  URL where auth was detected (login form page)
            destination:  Where to navigate after successful login

        Returns:
            AuthResult
        """
        cred = self._get_credentials(initial_url)
        if not cred:
            return AuthResult(False, AuthState.FAILED, f"no_credentials:{initial_url}")

        self.state    = AuthState.DETECT_ENTRY
        self._attempts = {}
        transitions   = 0

        logger.info(
            "AuthController: starting flow at %s using %s",
            initial_url,
            _select_playbook(initial_url).__name__,
        )

        terminal = {AuthState.SUCCESS, AuthState.FAILED, AuthState.BLOCKED_MFA}

        while self.state not in terminal:
            transitions += 1
            if transitions > self.MAX_TRANSITIONS:
                return AuthResult(False, AuthState.FAILED, "AuthController: max transitions exceeded")

            attempt   = self._tick_attempts()
            max_retries = (
                self.MAX_RETRIES_DETECT_ENTRY
                if self.state == AuthState.DETECT_ENTRY
                else self.MAX_RETRIES_PER_STATE
            )
            if attempt > max_retries:
                return AuthResult(
                    False, AuthState.FAILED,
                    f"AuthController: too many retries in state {self.state.value}",
                )

            # Re-read URL on every iteration so playbook selection stays current
            try:
                current_url = page.url
                playbook    = _select_playbook(current_url)
            except Exception:
                current_url = initial_url
                playbook    = _select_playbook(initial_url)

            if self.state == AuthState.DETECT_ENTRY:
                self._state_detect_entry(page, playbook)

            elif self.state == AuthState.FILL_IDENTIFIER:
                self._state_fill_identifier(page, cred, playbook)

            elif self.state == AuthState.CLICK_NEXT:
                self._state_click_next(page, playbook)

            elif self.state == AuthState.DETECT_METHOD:
                self._state_detect_method(page, playbook)

            elif self.state == AuthState.FILL_PASSWORD:
                self._state_fill_password(page, cred, playbook)

            elif self.state == AuthState.SUBMIT:
                self._state_submit(page, playbook)

            elif self.state == AuthState.POST_LOGIN_RETURN:
                return self._state_post_login(page, destination)

            time.sleep(self.STEP_DELAY)

        if self.state == AuthState.SUCCESS:
            return AuthResult(True, AuthState.SUCCESS, f"Logged in — now at {_safe_url(page)}")
        elif self.state == AuthState.BLOCKED_MFA:
            return AuthResult(False, AuthState.BLOCKED_MFA, "MFA/OTP required")
        else:
            return AuthResult(False, AuthState.FAILED, "Authentication failed")

    # ── State handlers ────────────────────────────────────────────────────────

    # CTA selectors — ordered from most specific to least.
    # Deliberately excludes bare "Login" (matches "Login Help", "Login Issues", etc.)
    _CTA_SELECTORS = [
        'a[href*="login"]:not([href*="loginhelp"]):not([href*="help"]):not([href*="forgot"])',
        'button:has-text("Log In")',
        'button:has-text("Log in")',
        'button:has-text("Sign In")',
        'button:has-text("Sign in")',
        'a:has-text("Log In")',
        'a:has-text("Log in")',
        'a:has-text("Sign In")',
        'a:has-text("Sign in")',
    ]

    # Text fragments that indicate we clicked the WRONG link (help/reset pages)
    _CTA_BAD_URL_HINTS = ("help", "forgot", "reset", "support", "faq", "recover")

    def _state_detect_entry(self, page, playbook) -> None:
        """
        Detect whether we're on a login form or a pre-login CTA page.
        Waits for the page to settle before checking so we don't race page loads.
        """
        # Wait for page to settle first — critical when called right after navigation
        try:
            page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass
        time.sleep(0.5)

        id_sels = playbook.IDENTIFIER_SELECTORS
        pw_sels = playbook.PASSWORD_SELECTORS

        # Check for identifier field with a short poll (3s) — handles Okta async render
        matched = self._wait_for_any(page, id_sels, timeout=3000)
        if matched:
            logger.info("AuthController: identifier field visible, advancing to fill_identifier")
            self._goto(AuthState.FILL_IDENTIFIER)
            return

        if self._first_visible(page, pw_sels):
            logger.info("AuthController: password field visible, advancing to fill_password")
            self._goto(AuthState.FILL_PASSWORD)
            return

        # No form found — look for a Login CTA button (e.g. D2L home page "Log In")
        # Try each CTA selector individually so we can verify each click was correct
        for cta_sel in self._CTA_SELECTORS:
            try:
                loc = page.locator(cta_sel)
                if loc.count() == 0 or not loc.first.is_visible():
                    continue
                pre_url = page.url
                loc.first.click(timeout=5000)
                logger.info("AuthController: clicked CTA via %s", cta_sel)
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=12000)
                except Exception:
                    pass
                time.sleep(1.5)
                post_url = page.url
                # Reject click if we landed on a help/reset/support page
                if any(h in post_url.lower() for h in self._CTA_BAD_URL_HINTS):
                    logger.warning("AuthController: CTA click landed on bad URL %s — navigating back", post_url)
                    try:
                        page.go_back(timeout=5000)
                        page.wait_for_load_state("domcontentloaded", timeout=5000)
                    except Exception:
                        pass
                    continue
                # Good — wait for the login form
                matched = self._wait_for_any(page, id_sels, timeout=8000)
                if matched:
                    self._goto(AuthState.FILL_IDENTIFIER)
                elif self._first_visible(page, pw_sels):
                    self._goto(AuthState.FILL_PASSWORD)
                else:
                    logger.debug("AuthController: form not visible yet after CTA click, staying in detect_entry")
                return
            except Exception:
                continue

        # Nothing found yet — page may still be loading
        logger.debug("AuthController: detect_entry — no form or CTA visible yet, retrying")

    def _state_fill_identifier(self, page, cred: dict, playbook) -> None:
        selectors = playbook.IDENTIFIER_SELECTORS

        matched = self._wait_for_any(page, selectors)
        if not matched:
            # Password visible already — single-page form, skip identifier step
            pw_sel = playbook.PASSWORD_SELECTORS
            if self._first_visible(page, pw_sel):
                logger.info("AuthController: password already visible, skipping identifier")
                self._goto(AuthState.FILL_PASSWORD)
            else:
                logger.warning("AuthController: identifier field not found, retrying")
            return

        username = cred.get("username", "")
        if not username:
            self._goto(AuthState.FAILED)
            return

        try:
            page.locator(matched).first.clear()
        except Exception:
            pass

        if self._fill(page, [matched], username, "identifier"):
            time.sleep(0.2)
            # If password is already on the same page, skip the Next step
            pw_sel = playbook.PASSWORD_SELECTORS
            if self._first_visible(page, pw_sel):
                logger.info("AuthController: password visible on same page, skipping Next")
                self._goto(AuthState.FILL_PASSWORD)
            else:
                self._goto(AuthState.CLICK_NEXT)
        # else: retry fill_identifier

    def _state_click_next(self, page, playbook) -> None:
        next_sels = playbook.NEXT_SELECTORS or [
            'button[type="submit"]',
            'input[type="submit"]',
            'button:has-text("Next")',
            'button:has-text("Continue")',
        ]

        clicked = self._click(page, next_sels, "Next/Continue")
        if not clicked:
            try:
                page.keyboard.press("Enter")
                clicked = True
                logger.info("AuthController: pressed Enter to advance")
            except Exception:
                pass

        if clicked:
            time.sleep(0.8)
            try:
                page.wait_for_load_state("domcontentloaded", timeout=8000)
            except Exception:
                pass
            self._goto(AuthState.DETECT_METHOD)
        # else: retry click_next

    def _state_detect_method(self, page, playbook) -> None:
        pw_sels     = playbook.PASSWORD_SELECTORS
        method_sels = playbook.METHOD_CHOOSER_SELECTORS or []

        # 1. Password field already visible — proceed directly
        if self._first_visible(page, pw_sels):
            logger.info("AuthController: password field visible")
            self._goto(AuthState.FILL_PASSWORD)
            return

        # 2. Method chooser visible — click Password option
        if method_sels:
            method_sel = self._first_visible(page, method_sels)
            if method_sel:
                logger.info("AuthController: method chooser found, clicking Password")
                self._click(page, [method_sel], "Password method")
                time.sleep(0.5)
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=5000)
                except Exception:
                    pass
                if self._wait_for_any(page, pw_sels):
                    self._goto(AuthState.FILL_PASSWORD)
                return

        # 3. Check for MFA/OTP
        if self._is_otp_page(page):
            self._goto(AuthState.BLOCKED_MFA)
            return

        # 4. Bounced back to identifier with error
        id_sels = playbook.IDENTIFIER_SELECTORS
        if self._first_visible(page, id_sels):
            if self._has_error_text(page, playbook):
                logger.error("AuthController: error on page after Next — failing")
                self._goto(AuthState.FAILED)
                return

        # Still loading — retry detect_method
        logger.debug("AuthController: detect_method — neither password nor method visible yet")

    def _state_fill_password(self, page, cred: dict, playbook) -> None:
        pw_sels = playbook.PASSWORD_SELECTORS

        matched = self._wait_for_any(page, pw_sels)
        if not matched:
            logger.warning("AuthController: password field not found, retrying")
            return

        password = cred.get("password", "")
        if not password:
            self._goto(AuthState.FAILED)
            return

        if self._fill(page, [matched], password, "password"):
            time.sleep(0.2)
            self._goto(AuthState.SUBMIT)
        # else: retry fill_password

    def _state_submit(self, page, playbook) -> None:
        submit_sels = playbook.SUBMIT_SELECTORS

        clicked = self._click(page, submit_sels, "Submit/Verify")
        if not clicked:
            try:
                page.keyboard.press("Enter")
                clicked = True
                logger.info("AuthController: pressed Enter to submit")
            except Exception:
                pass

        if not clicked:
            return  # retry submit

        try:
            page.wait_for_load_state("domcontentloaded", timeout=15000)
        except Exception:
            pass
        time.sleep(1.0)

        # MFA?
        if self._is_otp_page(page):
            self._goto(AuthState.BLOCKED_MFA)
            return

        # Error — still on login page with error message
        if self._has_error_text(page, playbook):
            logger.error("AuthController: submit failed — error on page")
            self._goto(AuthState.FAILED)
            return

        # Still on a login page but no error — maybe reloading, retry submit
        if self._is_login_page(page):
            logger.warning("AuthController: still on login page after submit, retrying")
            return

        # Navigated away — success
        self._goto(AuthState.POST_LOGIN_RETURN)

    # Selectors for post-login popups — checked in order, first visible wins
    _DISMISS_SELECTORS = [
        'button:has-text("Remind me later")',
        'button:has-text("Remind Me Later")',
        'button:has-text("Not now")',
        'button:has-text("Not Now")',
        'button:has-text("Maybe later")',
        'button:has-text("No thanks")',
        'button:has-text("Skip")',
        'button:has-text("Close")',
        'button:has-text("Dismiss")',
        'button:has-text("Got it")',
        'button:has-text("OK")',
        '[aria-label="Close"]',
        '[data-dismiss="modal"]',
        '.d2l-dialog-close',         # D2L-specific close button
        'd2l-button:has-text("No")', # D2L web component buttons
    ]

    # JavaScript that walks all shadow roots looking for dismiss buttons
    _DISMISS_JS = """
() => {
    const labels = [
        'remind me later', 'not now', 'maybe later', 'no thanks',
        'skip', 'close', 'dismiss', 'got it', 'ok'
    ];
    function findInShadow(root) {
        for (const el of root.querySelectorAll('button, [role="button"], d2l-button')) {
            const txt = (el.innerText || el.textContent || el.getAttribute('text') || '').toLowerCase().trim();
            if (labels.some(l => txt === l || txt.startsWith(l))) {
                el.click();
                return true;
            }
            if (el.shadowRoot && findInShadow(el.shadowRoot)) return true;
        }
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot && findInShadow(el.shadowRoot)) return true;
        }
        return false;
    }
    return findInShadow(document);
}
"""

    def _dismiss_popups(self, page, wait_seconds: float = 0.0) -> bool:
        """
        Dismiss any visible post-login popups.
        Tries standard CSS selectors first, then Shadow DOM JavaScript traversal.
        Returns True if a popup was dismissed.
        """
        if wait_seconds:
            time.sleep(wait_seconds)

        # Strategy 1: standard CSS selectors
        for sel in self._DISMISS_SELECTORS:
            try:
                loc = page.locator(sel)
                if loc.count() > 0 and loc.first.is_visible():
                    logger.info("AuthController: dismissing popup via %s", sel)
                    loc.first.click(timeout=3000)
                    time.sleep(0.5)
                    return True
            except Exception:
                continue

        # Strategy 2: get_by_role for accessibility-compliant components
        dismiss_labels = [
            "Remind me later", "Remind Me Later", "Not now", "Not Now",
            "Maybe later", "No thanks", "Skip", "Close", "Dismiss", "Got it",
        ]
        for label in dismiss_labels:
            try:
                btn = page.get_by_role("button", name=label, exact=True)
                if btn.count() > 0 and btn.first.is_visible():
                    logger.info("AuthController: dismissing popup by role/name '%s'", label)
                    btn.first.click(timeout=3000)
                    time.sleep(0.5)
                    return True
            except Exception:
                continue

        # Strategy 3: Shadow DOM traversal via JavaScript (catches d2l-dialog etc.)
        try:
            dismissed = page.evaluate(self._DISMISS_JS)
            if dismissed:
                logger.info("AuthController: dismissed popup via Shadow DOM JS")
                time.sleep(0.5)
                return True
        except Exception:
            pass

        return False

    def _state_post_login(self, page, destination: Optional[str]) -> AuthResult:
        # Navigate to intended destination if we're on an SSO intermediate page
        if destination:
            try:
                cur_netloc  = urlparse(page.url).netloc.lower()
                dest_netloc = urlparse(destination).netloc.lower()
                if cur_netloc != dest_netloc:
                    logger.info("AuthController: post-login navigating to %s", destination)
                    page.goto(destination, timeout=15000, wait_until="domcontentloaded")
            except Exception as exc:
                logger.warning("AuthController: post-login navigation error: %s", exc)

        # Wait for the page to fully settle, then dismiss popups.
        # D2L and others show notification dialogs ~1-3s after page load.
        try:
            page.wait_for_load_state("domcontentloaded", timeout=8000)
        except Exception:
            pass

        # Three passes with increasing delays to catch delayed popups
        for delay in (0.5, 2.0, 3.0):
            dismissed = self._dismiss_popups(page, wait_seconds=delay)
            if dismissed:
                # Check for a second popup (some sites stack them)
                self._dismiss_popups(page, wait_seconds=1.0)
                break

        return AuthResult(True, AuthState.SUCCESS, f"Logged in — at {_safe_url(page)}")

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _tick_attempts(self) -> int:
        n = self._attempts.get(self.state, 0) + 1
        self._attempts[self.state] = n
        return n

    def _goto(self, new_state: AuthState) -> None:
        logger.info("AuthController: %s → %s", self.state.value, new_state.value)
        self.state = new_state
        self._attempts[new_state] = 0

    def _first_visible(self, page, selectors: List[str]) -> Optional[str]:
        """Return first selector matching a visible element, or a DOM fallback."""
        dom_fallback = None
        for sel in selectors:
            try:
                loc = page.locator(sel)
                if loc.count() == 0:
                    continue
                if loc.first.is_visible():
                    return sel
                if dom_fallback is None:
                    dom_fallback = sel
            except Exception:
                continue
        return dom_fallback

    def _wait_for_any(self, page, selectors: List[str], timeout: int = None) -> Optional[str]:
        """Poll until any selector becomes visible. Returns matched selector or None."""
        timeout_ms = timeout if timeout is not None else self.FIELD_WAIT_TIMEOUT
        deadline   = time.time() + timeout_ms / 1000
        while time.time() < deadline:
            matched = self._first_visible(page, selectors)
            if matched:
                return matched
            time.sleep(0.3)
        return None

    def _click(self, page, selectors: List[str], label: str) -> bool:
        for sel in selectors:
            try:
                loc = page.locator(sel)
                if loc.count() > 0 and loc.first.is_visible():
                    loc.first.click(timeout=5000)
                    logger.info("AuthController: clicked %s via %s", label, sel)
                    return True
            except Exception:
                continue
        logger.warning("AuthController: could not click %s", label)
        return False

    def _fill(self, page, selectors: List[str], value: str, label: str) -> bool:
        for sel in selectors:
            try:
                loc = page.locator(sel)
                if loc.count() > 0 and loc.first.is_visible():
                    loc.first.fill(value, timeout=5000)
                    logger.info("AuthController: filled %s via %s", label, sel)
                    return True
            except Exception:
                continue
        logger.warning("AuthController: could not fill %s", label)
        return False

    def _is_otp_page(self, page) -> bool:
        try:
            from autonomy.login_detector import is_otp_page
            return is_otp_page(
                page.url,
                page.title(),
                page.evaluate("() => document.body.innerText || ''")[:500],
            )
        except Exception:
            return False

    def _is_login_page(self, page) -> bool:
        try:
            from autonomy.login_detector import is_login_page
            return is_login_page(
                page.url,
                page.title(),
                page.evaluate("() => document.body.innerText || ''")[:500],
            )
        except Exception:
            return False

    def _has_error_text(self, page, playbook) -> bool:
        try:
            text = page.evaluate("() => document.body.innerText || ''")[:800].lower()
            patterns = getattr(playbook, "ERROR_PATTERNS", [])
            return any(p.lower() in text for p in patterns)
        except Exception:
            return False

    def _get_credentials(self, url: str) -> Optional[dict]:
        try:
            from autonomy.auto_login import _credential_lookup_keys
            from autonomy.credential_vault import get_credential
            for key in _credential_lookup_keys(url):
                cred = get_credential(key)
                if cred:
                    logger.debug("AuthController: credentials found via key '%s'", key)
                    return cred
        except Exception as exc:
            logger.warning("AuthController: credential lookup error: %s", exc)
        return None


# ──────────────────────────────────────────────────────────────────────────────
# Utility
# ──────────────────────────────────────────────────────────────────────────────

def _safe_url(page) -> str:
    try:
        return page.url
    except Exception:
        return "unknown"
