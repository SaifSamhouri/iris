"""Utilities for redacting sensitive data before sending to external LLMs."""

from __future__ import annotations

import json
import logging
import re
from copy import deepcopy
from typing import Any, Dict, Iterable, List, Tuple

logger = logging.getLogger("iris.privacy")

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(
    r"\b(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\d{3})[-.\s]?\d{3}[-.\s]?\d{4}\b"
)
_SSN_RE = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{10,}\b", re.IGNORECASE)
_PRIVATE_KEY_RE = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]+?-----END [A-Z ]*PRIVATE KEY-----",
    re.MULTILINE,
)
_API_KEY_RE = re.compile(
    r"\b(?:sk|pk|rk|xox|ghp|pat|AIza)[A-Za-z0-9_-]{8,}\b"
)


def _luhn_ok(digits: str) -> bool:
    total = 0
    reverse = digits[::-1]
    for i, ch in enumerate(reverse):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _redact_cards(text: str) -> Tuple[str, bool]:
    changed = False

    def _replace(match: re.Match[str]) -> str:
        nonlocal changed
        raw = match.group(0)
        digits = re.sub(r"\D", "", raw)
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            changed = True
            return "[CARD]"
        return raw

    card_re = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
    return card_re.sub(_replace, text), changed


def redact_text(text: str) -> Tuple[str, bool]:
    if not text:
        return text, False

    changed = False
    redacted = text

    if _PRIVATE_KEY_RE.search(redacted):
        redacted = _PRIVATE_KEY_RE.sub("[PRIVATE_KEY]", redacted)
        changed = True

    if _BEARER_RE.search(redacted):
        redacted = _BEARER_RE.sub("Bearer [TOKEN]", redacted)
        changed = True

    if _API_KEY_RE.search(redacted):
        redacted = _API_KEY_RE.sub("[API_KEY]", redacted)
        changed = True

    for pattern, label in [
        (_EMAIL_RE, "[EMAIL]"),
        (_PHONE_RE, "[PHONE]"),
        (_SSN_RE, "[SSN]"),
    ]:
        if pattern.search(redacted):
            redacted = pattern.sub(label, redacted)
            changed = True

    redacted, card_changed = _redact_cards(redacted)
    changed = changed or card_changed

    return redacted, changed


def _redact_jsonish_string(text: str) -> Tuple[str, bool]:
    try:
        parsed = json.loads(text)
    except Exception:
        return redact_text(text)

    redacted_obj, changed = _redact_content(parsed)
    if not changed:
        return text, False

    try:
        return json.dumps(redacted_obj), True
    except Exception:
        return redact_text(text)


def _redact_content(content: Any) -> Tuple[Any, bool]:
    if isinstance(content, str):
        return _redact_jsonish_string(content)
    if isinstance(content, dict):
        # Never redact image_url payloads — base64 binary data triggers false-positive
        # regex matches (e.g. API key patterns) and corrupts the encoded image.
        if content.get("type") == "image_url":
            return content, False
        changed = False
        new_dict: Dict[str, Any] = {}
        for key, value in content.items():
            if key == "arguments" and isinstance(value, str):
                new_value, value_changed = _redact_jsonish_string(value)
            else:
                new_value, value_changed = _redact_content(value)
            new_dict[key] = new_value
            changed = changed or value_changed
        return new_dict, changed
    if isinstance(content, list):
        changed = False
        new_list: List[Any] = []
        for item in content:
            new_item, item_changed = _redact_content(item)
            new_list.append(new_item)
            changed = changed or item_changed
        return new_list, changed
    return content, False


def redact_messages(messages: Iterable[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], bool]:
    redacted_messages = deepcopy(list(messages))
    changed = False
    for msg in redacted_messages:
        if not isinstance(msg, dict):
            continue
        if "content" in msg:
            new_content, content_changed = _redact_content(msg["content"])
            if content_changed:
                msg["content"] = new_content
                changed = True
        if "tool_calls" in msg:
            new_tool_calls, tool_call_changed = _redact_content(msg["tool_calls"])
            if tool_call_changed:
                msg["tool_calls"] = new_tool_calls
                changed = True
    if changed:
        logger.debug("Redacted sensitive data before LLM request")
    return redacted_messages, changed
