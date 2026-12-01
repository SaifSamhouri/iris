"""
Auto-login handler — fills login forms using stored credentials.

If credentials are found in the vault, fills and submits automatically.
If not found, pauses the task so the user can provide them.
"""

import logging
import re
import time
from typing import Optional, Tuple
from urllib.parse import urlparse

from autonomy.credential_vault import get_credential, store_credential
from autonomy.login_detector import get_login_fields, is_otp_page, get_otp_field

logger = logging.getLogger("iris.autonomy.auto_login")


def _root_domain(url: str) -> str:
    """Extract root domain from a URL for credential lookup."""
    parsed = urlparse(url if "://" in url else f"https://{url}")
    netloc = parsed.netloc or url
    netloc = netloc.split(":")[0]  # strip port
    parts = netloc.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return netloc


def _credential_lookup_keys(url: str) -> list:
    """Return candidate credential keys to try, from most- to least-specific."""
    parsed = urlparse(url if "://" in url else f"https://{url}")
    netloc = (parsed.netloc or url).split(":")[0]
    parts = netloc.split(".")
    # e.g. "d2l.msu.edu" → ["msu.edu", "d2l.msu.edu", "d2l"]
    keys = []
    if len(parts) >= 2:
        keys.append(".".join(parts[-2:]))        # root domain: msu.edu
    keys.append(netloc)                          # full subdomain: d2l.msu.edu
    if len(parts) >= 2:
        keys.append(parts[0])                    # first label: d2l
    return keys


def attempt_auto_login(page, url: str) -> Tuple[bool, str]:
    """
    Attempt to log in automatically using stored credentials.

    Args:
        page: Playwright Page object
        url: Current page URL (used to look up credentials)

    Returns:
        (success, message)
        success=True if logged in, False if no credentials or login failed
        success=None if credentials not found (caller should ask user)
    """
    cred = None
    matched_domain = None
    for candidate in _credential_lookup_keys(url):
        cred = get_credential(candidate)
        if cred:
            matched_domain = candidate
            break

    if not cred:
        domain = _root_domain(url)
        logger.info("No stored credentials for: %s (tried several keys)", domain)
        return False, f"no_credentials:{domain}"

    domain = matched_domain

    logger.info("Found credentials for %s, attempting auto-login", domain)

    # Wait for the login form to be JS-rendered (Okta renders async)
    for _wait_sel in ['input[name="identifier"]', 'input[type="email"]', 'input[type="password"]']:
        try:
            page.wait_for_selector(f"{_wait_sel}:visible", timeout=6000)
            break
        except Exception:
            continue

    # If the page JS-redirected during the wait (e.g. d2l.msu.edu/loginh →
    # auth.msu.edu), follow the redirect and wait again for the actual form.
    try:
        live_url = page.url
        if live_url and live_url != url:
            logger.info(
                "JS redirect detected during form wait (%s → %s) — re-scanning",
                url, live_url,
            )
            url = live_url
            for _wait_sel in ['input[name="identifier"]', 'input[type="email"]', 'input[type="password"]']:
                try:
                    page.wait_for_selector(f"{_wait_sel}:visible", timeout=6000)
                    break
                except Exception:
                    continue
    except Exception:
        pass

    fields = get_login_fields(page)

    try:
        before_url = page.url

        # Okta/SSO fallback: if the detector found neither username nor password,
        # do a broader search for any visible text/email input that could be the
        # identifier field (handles auth providers with unusual markup)
        if not fields.get("username_selector") and not fields.get("password_selector"):
            _IDENTIFIER_FALLBACKS = [
                'input[name="identifier"]',
                'input[type="email"]',
                'input[type="text"]',
            ]
            for sel in _IDENTIFIER_FALLBACKS:
                try:
                    loc = page.locator(sel)
                    if loc.count() > 0 and loc.first.is_visible():
                        fields["username_selector"] = sel
                        logger.info("Okta fallback: using identifier field %s", sel)
                        break
                except Exception:
                    continue

        # Multi-step form (Okta style): username visible but no password yet
        if fields.get("username_selector") and not fields.get("password_selector"):
            logger.info("Multi-step login detected — filling username then clicking Next")
            if cred.get("username"):
                page.fill(fields["username_selector"], cred["username"], timeout=5000)
                time.sleep(0.3)

            # Click Next — prefer the selector the detector already found,
            # fall back to a broader search
            clicked_next = False
            if fields.get("submit_selector"):
                try:
                    page.click(fields["submit_selector"], timeout=5000)
                    clicked_next = True
                except Exception:
                    pass
            if not clicked_next:
                next_selectors = [
                    'input[type="submit"][value="Next"]',
                    'input[type="submit"][value="Sign in"]',
                    'button[type="submit"]',
                    'input[type="submit"]',
                    'button:has-text("Next")',
                    'button:has-text("Continue")',
                    'button:has-text("Sign in")',
                    'button:has-text("Log in")',
                ]
                for sel in next_selectors:
                    try:
                        loc = page.locator(sel)
                        if loc.count() > 0 and loc.first.is_visible():
                            page.click(sel, timeout=5000)
                            clicked_next = True
                            break
                    except Exception:
                        continue

            if not clicked_next:
                logger.warning("Multi-step: could not find Next button — pressing Enter")
                page.keyboard.press("Enter")

            # Wait for a visible password field to appear (not just any DOM node)
            try:
                page.wait_for_selector(
                    'input[type="password"]:visible',
                    timeout=8000,
                )
            except Exception:
                try:
                    page.wait_for_selector('input[type="password"]', timeout=3000)
                except Exception:
                    pass

            # Handle Okta "verify with email or password" choice screen.
            # If no password field is visible yet, look for a "Password" option
            # button and click it before proceeding.
            _PASSWORD_CHOICE_SELECTORS = [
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
            try:
                pw_visible = page.locator('input[type="password"]:visible').count() > 0
            except Exception:
                pw_visible = False

            if not pw_visible:
                for sel in _PASSWORD_CHOICE_SELECTORS:
                    try:
                        loc = page.locator(sel)
                        if loc.count() > 0 and loc.first.is_visible():
                            logger.info("Verification method choice detected — clicking Password option (%s)", sel)
                            loc.first.click(timeout=5000)
                            # Wait for password field after selecting method
                            try:
                                page.wait_for_selector('input[type="password"]:visible', timeout=8000)
                            except Exception:
                                pass
                            break
                    except Exception:
                        continue

            # Re-read fields now that password step should be visible
            fields = get_login_fields(page)

        if not fields.get("password_selector"):
            return False, "Could not find password field on login page"

        # Fill username if still needed (some multi-step forms clear it)
        if fields.get("username_selector") and cred.get("username"):
            try:
                current_val = page.input_value(fields["username_selector"])
                if not current_val:
                    page.fill(fields["username_selector"], cred["username"], timeout=5000)
            except Exception:
                pass
            time.sleep(0.3)

        # Fill password
        if cred.get("password"):
            page.fill(fields["password_selector"], cred["password"], timeout=5000)
            time.sleep(0.3)

        # Submit
        if fields.get("submit_selector"):
            page.click(fields["submit_selector"], timeout=5000)
        else:
            page.keyboard.press("Enter")

        # Wait for navigation
        try:
            page.wait_for_load_state("domcontentloaded", timeout=10000)
        except Exception:
            pass

        after_url = page.url

        # Check if we landed on an OTP/MFA screen
        try:
            page.wait_for_load_state("domcontentloaded", timeout=5000)
        except Exception:
            pass

        try:
            otp_title = page.title()
            otp_text = page.evaluate("() => document.body.innerText || ''")[:500]
            otp_url = page.url
        except Exception:
            otp_title, otp_text, otp_url = "", "", after_url

        if is_otp_page(otp_url, otp_title, otp_text):
            logger.info("MFA/OTP screen detected for %s — asking user for code", domain)
            otp_code = _ask_for_otp(domain)
            if not otp_code:
                return False, "otp_timeout"
            otp_sel = get_otp_field(page)
            if not otp_sel:
                # Try typing into whatever is focused
                page.keyboard.type(otp_code)
            else:
                page.fill(otp_sel, otp_code, timeout=5000)
            page.keyboard.press("Enter")
            try:
                page.wait_for_load_state("domcontentloaded", timeout=10000)
            except Exception:
                pass
            after_url = page.url
            logger.info("OTP submitted for %s", domain)

        # Check for login success — URL should change or error text absent
        if after_url != before_url:
            logger.info("Auto-login succeeded for %s (URL changed)", domain)
            return True, f"Logged in to {domain}"

        # Check for error messages on page
        page_text = ""
        try:
            page_text = page.evaluate("() => document.body.innerText").lower()
        except Exception:
            pass

        error_hints = ["incorrect", "invalid", "wrong password", "failed", "error"]
        if any(h in page_text for h in error_hints):
            logger.warning("Auto-login failed for %s — error on page", domain)
            return False, f"Login failed for {domain} — incorrect credentials?"

        logger.info("Auto-login likely succeeded for %s", domain)
        return True, f"Logged in to {domain}"

    except Exception as exc:
        logger.error("Auto-login error for %s: %s", domain, exc)
        return False, f"Login error: {exc}"


def _ask_for_otp(domain: str) -> Optional[str]:
    """Speak a prompt asking for the MFA code and listen for the response."""
    try:
        from voice import speak
        from ears import listen_for_command
        speak(f"I need the verification code for {domain}. What's the code?")
        response = listen_for_command(max_wait=60)
        if not response:
            return None
        # Extract digits from spoken response — handle "one two three four five six" or "123456"
        digits = re.sub(r'\D', '', response)
        if len(digits) >= 4:
            logger.info("Got OTP code (%d digits) for %s", len(digits), domain)
            return digits
        # Fallback: try word-to-digit conversion for spelled-out codes
        words = response.lower().split()
        word_map = {"zero":"0","one":"1","two":"2","three":"3","four":"4",
                    "five":"5","six":"6","seven":"7","eight":"8","nine":"9"}
        converted = "".join(word_map[w] for w in words if w in word_map)
        if len(converted) >= 4:
            return converted
        return digits or None
    except Exception as exc:
        logger.error("Failed to get OTP from user: %s", exc)
        return None


def save_credential_interactive(site: str, username: str, password: str) -> bool:
    """
    Save a credential provided by the user.

    Args:
        site: Site domain or URL
        username: Username / email
        password: Password (never logged)

    Returns:
        True if saved successfully
    """
    ok = store_credential(site, username, password)
    if ok:
        logger.info("Saved credential for site: %s (user: %s)", site, username)
    else:
        logger.warning("Failed to save credential for: %s", site)
    return ok
