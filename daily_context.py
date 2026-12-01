from __future__ import annotations

import copy
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List

from capabilities.common import safe_groq_completion
from privacy_utils import redact_text

logger = logging.getLogger("iris.daily_context")

_DAILY_DIR = os.path.expanduser("~/.iris/daily")
_SUMMARY_REFRESH_SECONDS = 600.0
_SUMMARY_RETRY_SECONDS = 120.0
_SUMMARY_MIN_ITEMS = 1
_MAX_CONVERSATIONS = 160
_MAX_APP_SESSIONS = 80
_MAX_INTENTIONS = 40
_MAX_TEXT = 260
_MAX_RESPONSE_TEXT = 220

_ACKNOWLEDGEMENTS = {
    "thanks",
    "thank you",
    "okay",
    "ok",
    "got it",
    "sure",
    "sounds good",
    "perfect",
    "great",
    "nice",
    "cool",
    "alright",
    "yes",
    "no",
    "yep",
    "nope",
    "good",
    "fine",
}

_ACTION_PREFIXES = (
    "open ",
    "play ",
    "pause",
    "skip",
    "click ",
    "tap ",
    "press ",
    "hit ",
    "type ",
    "scroll ",
    "search ",
    "find ",
    "go to ",
    "close ",
    "launch ",
    "quit ",
    "take ",
    "screenshot",
    "read ",
    "send ",
    "reply ",
    "turn on",
    "turn off",
    "set ",
    "remind me",
    "log me in",
    "log into ",
    "autofill ",
)

_SENSITIVE_TOOL_NAMES = {
    "type_text",
    "chrome_fill_input",
    "chrome_fill_by_placeholder",
    "set_text_field_by_name",
    "autofill_login",
    "complete_2fa",
    "get_credential",
}

_INTENT_PATTERNS = [
    re.compile(r"\b(i want to\s+[^.!?;\n]+)", re.I),
    re.compile(r"\b(i need to\s+[^.!?;\n]+)", re.I),
    re.compile(r"\b(i'm working on\s+[^.!?;\n]+)", re.I),
    re.compile(r"\b(i am working on\s+[^.!?;\n]+)", re.I),
    re.compile(r"\b(i'm trying to\s+[^.!?;\n]+)", re.I),
    re.compile(r"\b(i am trying to\s+[^.!?;\n]+)", re.I),
    re.compile(r"\b(i plan to\s+[^.!?;\n]+)", re.I),
    re.compile(r"\b(i'm going to\s+[^.!?;\n]+)", re.I),
    re.compile(r"\b(i am going to\s+[^.!?;\n]+)", re.I),
    re.compile(r"\b(today i want to\s+[^.!?;\n]+)", re.I),
    re.compile(r"\b(today i need to\s+[^.!?;\n]+)", re.I),
]

_INLINE_SECRET_RE = re.compile(
    r"(?i)\b(password|passcode|pin|otp|2fa|verification code|security code)\b\s*(?:is|=|:)?\s*[A-Za-z0-9._@#$%^&*+\-]{2,}"
)


@dataclass
class _DailyContextState:
    day_key: str = ""
    path: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    persist_scheduled: bool = False
    persist_needed: bool = False
    last_summary_attempt: float = 0.0


_STATE = _DailyContextState()
_LOCK = threading.RLock()


def _today_key() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _journal_path(day_key: str) -> str:
    return os.path.join(_DAILY_DIR, f"{day_key}.json")


def _new_journal(day_key: str) -> Dict[str, Any]:
    now = _now_iso()
    return {
        "date": day_key,
        "created_at": now,
        "updated_at": now,
        "conversations": [],
        "app_sessions": [],
        "intentions": [],
        "summary_cache": "",
        "summary_generated_at": 0.0,
        "summary_source_count": 0,
    }


def _normalize_journal(day_key: str, raw: Any) -> Dict[str, Any]:
    journal = _new_journal(day_key)
    if isinstance(raw, dict):
        journal["created_at"] = raw.get("created_at") or journal["created_at"]
        journal["updated_at"] = raw.get("updated_at") or journal["updated_at"]
        journal["conversations"] = raw.get("conversations") if isinstance(raw.get("conversations"), list) else []
        journal["app_sessions"] = raw.get("app_sessions") if isinstance(raw.get("app_sessions"), list) else []
        journal["intentions"] = raw.get("intentions") if isinstance(raw.get("intentions"), list) else []
        journal["summary_cache"] = raw.get("summary_cache") if isinstance(raw.get("summary_cache"), str) else ""
        try:
            journal["summary_generated_at"] = float(raw.get("summary_generated_at") or 0.0)
        except Exception:
            journal["summary_generated_at"] = 0.0
        try:
            journal["summary_source_count"] = int(raw.get("summary_source_count") or 0)
        except Exception:
            journal["summary_source_count"] = 0
    journal["date"] = day_key
    journal["conversations"] = journal["conversations"][-_MAX_CONVERSATIONS:]
    journal["app_sessions"] = journal["app_sessions"][-_MAX_APP_SESSIONS:]
    journal["intentions"] = journal["intentions"][-_MAX_INTENTIONS:]
    return journal


def _load_journal(day_key: str) -> tuple[str, Dict[str, Any]]:
    path = _journal_path(day_key)
    if not os.path.exists(path):
        return path, _new_journal(day_key)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except Exception as exc:
        logger.warning("Daily context load failed: %s", exc)
        return path, _new_journal(day_key)
    return path, _normalize_journal(day_key, raw)


def _persist_snapshot(path: str, snapshot: Dict[str, Any]) -> None:
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        temp_path = f"{path}.tmp"
        with open(temp_path, "w", encoding="utf-8") as handle:
            json.dump(snapshot, handle, ensure_ascii=False, indent=2)
        os.replace(temp_path, path)
    except Exception as exc:
        logger.warning("Daily context persist failed: %s", exc)


def _schedule_persist_unlocked() -> None:
    if _STATE.persist_scheduled:
        _STATE.persist_needed = True
        return
    _STATE.persist_scheduled = True

    def _worker() -> None:
        while True:
            with _LOCK:
                snapshot = copy.deepcopy(_STATE.data)
                path = _STATE.path
                _STATE.persist_needed = False
            _persist_snapshot(path, snapshot)
            with _LOCK:
                if _STATE.persist_needed:
                    continue
                _STATE.persist_scheduled = False
                break

    threading.Thread(target=_worker, daemon=True).start()


def _ensure_loaded() -> None:
    day_key = _today_key()
    with _LOCK:
        if _STATE.day_key == day_key and _STATE.data:
            return
    path, data = _load_journal(day_key)
    with _LOCK:
        _STATE.day_key = day_key
        _STATE.path = path
        _STATE.data = data
        _STATE.last_summary_attempt = 0.0


def _compact(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _truncate(text: str, limit: int = _MAX_TEXT) -> str:
    text = _compact(text)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _sanitize_text(text: str, limit: int = _MAX_TEXT) -> str:
    safe_text, _ = redact_text(_compact(text))
    safe_text = _INLINE_SECRET_RE.sub(lambda match: f"{match.group(1)} [REDACTED]", safe_text)
    return _truncate(safe_text, limit=limit)


def _normalize_tool_names(tool_names) -> List[str]:
    seen = set()
    names = []
    for raw in tool_names or []:
        name = _compact(str(raw))
        if not name or name in seen:
            continue
        seen.add(name)
        names.append(name)
    return names


_CONTRACTIONS = [
    (re.compile(r"\bwanna\b", re.I), "want to"),
    (re.compile(r"\bgonna\b", re.I), "going to"),
    (re.compile(r"\bgotta\b", re.I), "got to"),
    (re.compile(r"\bhafta\b", re.I), "have to"),
    (re.compile(r"\btryna\b", re.I), "trying to"),
]

def _expand_contractions(text: str) -> str:
    for pattern, replacement in _CONTRACTIONS:
        text = pattern.sub(replacement, text)
    return text


def _extract_intentions(text: str) -> List[str]:
    intentions: List[str] = []
    seen = set()
    text = _expand_contractions(text or "")
    for pattern in _INTENT_PATTERNS:
        for match in pattern.finditer(text):
            value = _truncate(match.group(1), limit=140)
            key = value.lower()
            if value and key not in seen:
                seen.add(key)
                intentions.append(value)
    return intentions


def _is_action_like(user_message: str, tool_names: List[str]) -> bool:
    lower = _compact(user_message).lower()
    if not lower:
        return False
    if lower.endswith("?"):
        return False
    if any(lower.startswith(prefix) for prefix in _ACTION_PREFIXES):
        return True
    if tool_names and len(lower.split()) <= 10 and not re.search(r"\b(i|i'm|i am|my|me|we)\b", lower):
        return True
    return False


def _should_skip_exchange(user_message: str, iris_response: str, tool_names: List[str], intentions: List[str]) -> bool:
    if intentions:
        return False
    lower = _compact(user_message).lower()
    if not lower and not _compact(iris_response):
        return True
    if lower in _ACKNOWLEDGEMENTS:
        return True
    if len(lower.split()) < 3 and len(_compact(iris_response).split()) < 6:
        return True
    if any(name in _SENSITIVE_TOOL_NAMES for name in tool_names) and _is_action_like(user_message, tool_names):
        return True
    if _is_action_like(user_message, tool_names):
        return True
    return False


def _touch_unlocked() -> None:
    _STATE.data["updated_at"] = _now_iso()


def _append_intentions_unlocked(intentions: List[str], timestamp: str) -> None:
    existing = {
        _compact((item or {}).get("text", "")).lower()
        for item in _STATE.data.get("intentions", [])
        if isinstance(item, dict)
    }
    for intent in intentions:
        key = _compact(intent).lower()
        if not key or key in existing:
            continue
        existing.add(key)
        _STATE.data.setdefault("intentions", []).append({
            "timestamp": timestamp,
            "text": intent,
        })
    _STATE.data["intentions"] = _STATE.data.get("intentions", [])[-_MAX_INTENTIONS:]


def record_conversation(user_message, iris_response, tool_names=None):
    try:
        _ensure_loaded()
        safe_user = _sanitize_text(user_message)
        safe_response = _sanitize_text(iris_response, limit=_MAX_RESPONSE_TEXT)
        names = _normalize_tool_names(tool_names)
        intentions = _extract_intentions(safe_user)
        if _should_skip_exchange(safe_user, safe_response, names, intentions):
            return
        timestamp = _now_iso()
        entry = {
            "timestamp": timestamp,
            "user": safe_user,
            "response": safe_response,
            "tool_names": names,
            "intentions": intentions,
        }
        with _LOCK:
            _STATE.data.setdefault("conversations", []).append(entry)
            _STATE.data["conversations"] = _STATE.data.get("conversations", [])[-_MAX_CONVERSATIONS:]
            if intentions:
                _append_intentions_unlocked(intentions, timestamp)
            _touch_unlocked()
            _schedule_persist_unlocked()
    except Exception as exc:
        logger.debug("Daily conversation record skipped: %s", exc)


def record_app_session(app, duration_minutes, document=""):
    try:
        minutes = int(duration_minutes or 0)
    except Exception:
        minutes = 0
    if minutes < 5:
        return
    try:
        _ensure_loaded()
        safe_app = _sanitize_text(app, limit=80)
        safe_document = _sanitize_text(document, limit=120)
        if not safe_app:
            return
        entry = {
            "timestamp": _now_iso(),
            "app": safe_app,
            "duration_minutes": minutes,
            "document": safe_document,
        }
        with _LOCK:
            _STATE.data.setdefault("app_sessions", []).append(entry)
            _STATE.data["app_sessions"] = _STATE.data.get("app_sessions", [])[-_MAX_APP_SESSIONS:]
            _touch_unlocked()
            _schedule_persist_unlocked()
    except Exception as exc:
        logger.debug("Daily app session record skipped: %s", exc)


def _source_count(data: Dict[str, Any]) -> int:
    return len(data.get("conversations", [])) + len(data.get("app_sessions", []))


def _snapshot_intentions(data: Dict[str, Any], limit: int = 5) -> List[str]:
    seen = set()
    results: List[str] = []

    for item in reversed(data.get("intentions", [])):
        if not isinstance(item, dict):
            continue
        text = _truncate(item.get("text", ""), limit=140)
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        results.append(text)
        if len(results) >= limit:
            return results

    for entry in reversed(data.get("conversations", [])):
        for text in reversed(entry.get("intentions") or []):
            value = _truncate(text, limit=140)
            key = value.lower()
            if not value or key in seen:
                continue
            seen.add(key)
            results.append(value)
            if len(results) >= limit:
                return results

    return results


def get_today_intentions() -> List[str]:
    try:
        _ensure_loaded()
        with _LOCK:
            data = copy.deepcopy(_STATE.data)
        return _snapshot_intentions(data, limit=5)
    except Exception as exc:
        logger.debug("Daily intentions unavailable: %s", exc)
        return []


def _has_enough_context(data: Dict[str, Any]) -> bool:
    return bool(_snapshot_intentions(data, limit=1)) or _source_count(data) >= _SUMMARY_MIN_ITEMS


def _format_app_session(entry: Dict[str, Any]) -> str:
    app = _truncate(entry.get("app", ""), limit=60)
    document = _truncate(entry.get("document", ""), limit=80)
    minutes = int(entry.get("duration_minutes") or 0)
    if document:
        return f"{app} for {minutes} minutes on {document}"
    return f"{app} for {minutes} minutes"


def _summary_notes(data: Dict[str, Any]) -> str:
    lines: List[str] = []
    for intention in reversed(_snapshot_intentions(data, limit=4)):
        lines.append(f"Intent: {intention}")
    for session in data.get("app_sessions", [])[-6:]:
        lines.append(f"App session: {_format_app_session(session)}")
    for entry in data.get("conversations", [])[-8:]:
        user = _truncate(entry.get("user", ""), limit=160)
        response = _truncate(entry.get("response", ""), limit=140)
        tools = ", ".join(entry.get("tool_names") or [])
        note = f"Conversation: {user}"
        if response:
            note += f" | Iris: {response}"
        if tools:
            note += f" | tools: {tools}"
        lines.append(note)
    text = "\n".join(lines)
    if len(text) <= 3200:
        return text
    return text[-3200:]


def _humanize_intention(intent: str) -> str:
    lower = intent.lower()
    replacements = [
        ("i want to", "he wants to"),
        ("i need to", "he needs to"),
        ("i'm working on", "he's working on"),
        ("i am working on", "he's working on"),
        ("i'm trying to", "he's trying to"),
        ("i am trying to", "he's trying to"),
        ("i plan to", "he plans to"),
        ("i'm going to", "he's going to"),
        ("i am going to", "he's going to"),
        ("today i want to", "he wants to"),
        ("today i need to", "he needs to"),
    ]
    for prefix, replacement in replacements:
        if lower.startswith(prefix):
            suffix = intent[len(prefix):].strip()
            return f"{replacement} {suffix}".strip()
    return intent


def _ensure_sentence(text: str) -> str:
    text = _truncate(text, limit=180)
    if not text:
        return ""
    if text.endswith((".", "!", "?")):
        return text
    return text + "."


def _fallback_summary(data: Dict[str, Any]) -> str:
    parts: List[str] = []
    intentions = _snapshot_intentions(data, limit=2)
    if intentions:
        parts.append(_ensure_sentence(f"Earlier today, Saif said {_humanize_intention(intentions[0])}"))
        if len(intentions) > 1:
            parts.append(_ensure_sentence(f"He also mentioned {_humanize_intention(intentions[1])}"))
    sessions = data.get("app_sessions", [])[-2:]
    if sessions:
        if len(sessions) == 1:
            parts.append(_ensure_sentence(f"He spent time in {_format_app_session(sessions[0])}"))
        else:
            parts.append(_ensure_sentence(f"He spent time in {_format_app_session(sessions[-2])}, then {_format_app_session(sessions[-1])}"))
    conversations = [
        _truncate(entry.get("user", ""), limit=120)
        for entry in data.get("conversations", [])[-2:]
        if _truncate(entry.get("user", ""), limit=120)
    ]
    if conversations:
        parts.append(_ensure_sentence(f"More recently, he talked about {conversations[-1]}"))
    summary = " ".join(part for part in parts if part)
    return _truncate(summary, limit=520)


def _generate_summary(data: Dict[str, Any]) -> str:
    notes = _summary_notes(data)
    if not notes:
        return ""
    prompt = (
        "Write a compact TODAY SO FAR summary for Iris's working memory. "
        "Use 3 to 5 sentences in plain English. Mention explicit user goals and ongoing work when present. "
        "Mention app usage only when it clarifies what the user has been doing. "
        "Do not mention internal tools, JSON, or speculation. Keep it under 120 words.\n\n"
        f"Notes:\n{notes}\n\nSummary:"
    )
    try:
        response = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=180,
            temperature=0.2,
        )
        content = _compact(response.choices[0].message.content.strip())
        return _truncate(content, limit=520)
    except Exception as exc:
        logger.debug("Daily summary generation failed: %s", exc)
        return ""


def get_daily_summary() -> str:
    try:
        _ensure_loaded()
        with _LOCK:
            data = copy.deepcopy(_STATE.data)
            last_attempt = _STATE.last_summary_attempt
        if not _has_enough_context(data):
            return ""
        now = time.time()
        cached = _truncate(data.get("summary_cache", ""), limit=520)
        generated_at = float(data.get("summary_generated_at") or 0.0)
        current_sources = _source_count(data)
        cached_sources = int(data.get("summary_source_count") or 0)
        if cached and cached_sources == current_sources:
            return cached
        if cached and (now - generated_at) < _SUMMARY_REFRESH_SECONDS:
            return cached
        if now - last_attempt < _SUMMARY_RETRY_SECONDS:
            return cached or _fallback_summary(data)
        with _LOCK:
            _STATE.last_summary_attempt = now
        summary = _generate_summary(data) or _fallback_summary(data)
        if not summary:
            return cached
        with _LOCK:
            if _STATE.day_key != data.get("date"):
                return summary
            _STATE.data["summary_cache"] = summary
            _STATE.data["summary_generated_at"] = now
            _STATE.data["summary_source_count"] = current_sources
            _touch_unlocked()
            _schedule_persist_unlocked()
        return summary
    except Exception as exc:
        logger.debug("Daily summary unavailable: %s", exc)
        return ""


def startup_load() -> str:
    _ensure_loaded()
    return get_daily_summary()
