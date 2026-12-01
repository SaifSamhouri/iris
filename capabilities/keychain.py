"""
macOS Keychain access for Iris — read credentials via the `security` CLI.

No third-party libraries required.

Security rules enforced here:
  - Passwords are NEVER logged or printed.
  - Credentials are NEVER stored — read and pass directly, then discard.
  - Access denied returns None silently — no error details exposed.
"""

import logging
import re
import subprocess

logger = logging.getLogger("iris.keychain")


def get_internet_password(service: str) -> dict | None:
    """
    Look up internet credentials for a service in macOS Keychain.

    Runs: security find-internet-password -s "<service>" -g
    Parses:
      - "acct" field → username
      - "password: " line → password

    Returns {"username": "...", "password": "..."} or None if not found / denied.
    Passwords are never logged.
    """
    if not service:
        return None
    try:
        result = subprocess.run(
            ["security", "find-internet-password", "-s", service, "-g"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            return None

        output = result.stdout + result.stderr

        username = None
        acct_match = re.search(r'"acct"<blob>="([^"]*)"', output)
        if acct_match:
            username = acct_match.group(1)

        password = None
        pw_match = re.search(r'^password:\s*"(.*)"$', output, re.MULTILINE)
        if pw_match:
            password = pw_match.group(1)

        if username is None and password is None:
            return None

        return {"username": username or "", "password": password or ""}

    except Exception:
        return None


def list_keychain_services() -> list:
    """
    Return a deduplicated list of stored internet service names from the default keychain.
    Lets Iris see what credentials are available without exposing any secrets.
    """
    try:
        result = subprocess.run(
            ["security", "dump-keychain"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return []

        services = re.findall(r'"svce"<blob>="([^"]+)"', result.stdout)

        seen = set()
        unique = []
        for s in services:
            if s not in seen:
                seen.add(s)
                unique.append(s)
        return unique

    except Exception:
        return []
