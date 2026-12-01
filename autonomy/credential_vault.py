"""
Credential vault — secure storage for site logins using macOS Keychain.

Passwords are stored only in Keychain, never in plain text or logs.
"""

import logging
import re
import subprocess
from typing import Optional
from urllib.parse import urlparse

logger = logging.getLogger("iris.autonomy.credential_vault")

_KEY_PREFIX = "iris.credential"


def _site_key(site: str) -> str:
    """Normalize a site into a keychain service key using root domain."""
    site = site.strip().lower()
    if not site.startswith(("http://", "https://")):
        site = f"https://{site}"
    parsed = urlparse(site)
    netloc = (parsed.netloc or site).split(":")[0]  # strip port
    # Use root domain (last 2 parts) so subdomains share credentials
    parts = netloc.split(".")
    root = ".".join(parts[-2:]) if len(parts) >= 2 else netloc
    return f"{_KEY_PREFIX}.{root}"


def store_credential(site: str, username: str, password: str) -> bool:
    """
    Store a credential in macOS Keychain.

    Returns True if successful, False otherwise.
    Passwords are never logged.
    """
    if not site or not username or not password:
        return False
    key = _site_key(site)
    try:
        # Delete existing entry first (add fails if key exists)
        subprocess.run(
            ["security", "delete-internet-password", "-s", key],
            capture_output=True, timeout=5,
        )
        result = subprocess.run(
            ["security", "add-internet-password", "-s", key, "-a", username, "-w", password],
            capture_output=True, timeout=5,
        )
        if result.returncode == 0:
            logger.info("Stored credential for: %s (user: %s)", key, username)
            return True
        logger.warning("Failed to store credential for %s: rc=%d", key, result.returncode)
        return False
    except Exception as exc:
        logger.error("store_credential error: %s", exc)
        return False


def get_credential(site: str) -> Optional[dict]:
    """
    Retrieve a credential from macOS Keychain.

    Returns {"username": "...", "password": "..."} or None.
    Passwords are never logged.
    """
    if not site:
        return None
    key = _site_key(site)
    try:
        result = subprocess.run(
            ["security", "find-internet-password", "-s", key, "-g"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode != 0:
            return None

        output = result.stdout + result.stderr

        acct_match = re.search(r'"acct"<blob>="([^"]*)"', output)
        pw_match = re.search(r'^password:\s*"(.*)"$', output, re.MULTILINE)

        if not acct_match and not pw_match:
            return None

        return {
            "username": acct_match.group(1) if acct_match else "",
            "password": pw_match.group(1) if pw_match else "",
        }
    except Exception as exc:
        logger.error("get_credential error: %s", exc)
        return None


def delete_credential(site: str) -> bool:
    """Delete a stored credential from Keychain."""
    if not site:
        return False
    key = _site_key(site)
    try:
        result = subprocess.run(
            ["security", "delete-internet-password", "-s", key],
            capture_output=True, timeout=5,
        )
        logger.info("Deleted credential for: %s", key)
        return result.returncode == 0
    except Exception as exc:
        logger.error("delete_credential error: %s", exc)
        return False


def list_sites() -> list:
    """List all sites Iris has stored credentials for."""
    try:
        result = subprocess.run(
            ["security", "dump-keychain"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            return []

        services = re.findall(r'"svce"<blob>="([^"]+)"', result.stdout)
        prefix = f"{_KEY_PREFIX}."
        sites = [s[len(prefix):] for s in services if s.startswith(prefix)]
        return sorted(set(sites))
    except Exception as exc:
        logger.error("list_sites error: %s", exc)
        return []
