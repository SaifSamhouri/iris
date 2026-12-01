"""
Response cache for Iris — three layers:

  Layer 1 — Instant computed answers (time, date)
             No subprocess, no API. Returns in <1ms.

  Layer 2 — Short-TTL subprocess results (battery, wifi/IP)
             Runs pmset / ipconfig once, caches for 30-120s.
             Subsequent hits are instant; avoids re-running subprocesses
             and bypasses the entire LLM pipeline.

  Layer 3 — LLM output cache for stable repeated queries
             (definitions, facts, system stats, weather)
             Keyed on a normalised query string, with per-category TTLs.
             Only activates for patterns that are genuinely cacheable —
             dynamic, context-dependent answers are never cached.
"""

from __future__ import annotations

import logging
import re
import subprocess
import threading
import time
from datetime import datetime
from typing import Callable

logger = logging.getLogger("iris.cache")

# ─────────────────────────────────────────────────────────────────────────────
# Generic TTL store  (thread-safe)
# ─────────────────────────────────────────────────────────────────────────────

_store: dict[str, tuple] = {}
_store_lock = threading.Lock()


def _get(key: str):
    with _store_lock:
        entry = _store.get(key)
    if entry and time.time() < entry[1]:
        return entry[0]
    return None


def _set(key: str, value, ttl: float) -> None:
    with _store_lock:
        _store[key] = (value, time.time() + ttl)


def cache_clear() -> None:
    """Wipe all entries (used in tests and for debug resets)."""
    with _store_lock:
        _store.clear()


def cache_stats() -> dict:
    with _store_lock:
        snapshot = list(_store.values())
    now = time.time()
    live = sum(1 for _, exp in snapshot if now < exp)
    return {"entries": len(snapshot), "live": live, "expired": len(snapshot) - live}


# ─────────────────────────────────────────────────────────────────────────────
# Layer 1 — Instant computed (zero I/O)
# ─────────────────────────────────────────────────────────────────────────────

def _answer_time(_: str) -> str:
    now = datetime.now()
    h = now.strftime("%I").lstrip("0") or "12"
    return f"It's {h}:{now.strftime('%M %p')}."


def _answer_date(_: str) -> str:
    return datetime.now().strftime("%A, %B %d") + "."


# ─────────────────────────────────────────────────────────────────────────────
# Layer 2 — Cached subprocess results
# ─────────────────────────────────────────────────────────────────────────────

def _fetch_battery() -> str | None:
    try:
        r = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5)
        raw = r.stdout
        pct_m = re.search(r"(\d+)%", raw)
        if not pct_m:
            return None
        pct = int(pct_m.group(1))
        charging = "charging" in raw.lower() and "discharging" not in raw.lower()
        t_m = re.search(r"(\d+:\d+) remaining", raw)
        if pct == 100:
            return "Fully charged."
        info = f"{pct}%"
        if charging:
            info += " — charging"
            if t_m:
                info += f", {t_m.group(1)} to full"
        else:
            info += " — on battery"
            if t_m:
                info += f", {t_m.group(1)} remaining"
        return info + "."
    except Exception:
        return None


def _answer_battery(_: str) -> str | None:
    hit = _get("battery")
    if hit:
        logger.info("Cache hit: battery (TTL)")
        return hit
    result = _fetch_battery()
    if result:
        _set("battery", result, ttl=60)
    return result


def _fetch_wifi() -> str | None:
    try:
        for iface in ["en0", "en1"]:
            r = subprocess.run(
                ["ipconfig", "getifaddr", iface],
                capture_output=True, text=True, timeout=5,
            )
            ip = r.stdout.strip()
            if ip:
                return f"Connected — IP is {ip}."
        return "No active network connection."
    except Exception:
        return None


def _answer_wifi(_: str) -> str | None:
    hit = _get("wifi")
    if hit:
        logger.info("Cache hit: wifi (TTL)")
        return hit
    result = _fetch_wifi()
    if result:
        _set("wifi", result, ttl=120)
    return result


# ─────────────────────────────────────────────────────────────────────────────
# Fast-path pattern table
# ─────────────────────────────────────────────────────────────────────────────
# Each entry: (compiled_regex, handler, optional_exclusion_regex | None)
# Exclusion pattern causes the fast-path to be skipped for that entry.

_FAST_PATHS: list[tuple[re.Pattern, Callable, re.Pattern | None]] = [
    (
        re.compile(
            r"\b("
            r"what.{0,10}time (is it|now|right now)"
            r"|what(?:'?s?|\s+is)\s+(?:the\s+)?time"
            r"|time now"
            r"|current time"
            r"|tell me the time"
            r"|what time"
            r")\b",
            re.I,
        ),
        _answer_time,
        # Exclude timezone / location queries: "what time is it in Tokyo", "UTC time"
        re.compile(r"\b(in [A-Z][a-z]{2,}|at [A-Z][a-z]{2,}|timezone|zone|gmt|utc|pst|est|cst|mst|convert)\b", re.I),
    ),
    (
        re.compile(
            r"\b("
            r"what.{0,10}(day is (it|today)|today.{0,5}date|the date)"
            r"|what(?:'?s?|\s+is)\s+today"
            r"|what day"
            r"|today.{0,5}date"
            r")\b",
            re.I,
        ),
        _answer_date,
        # Exclude "what day is Christmas / Thanksgiving / next Monday"
        re.compile(r"\b(christmas|thanksgiving|holiday|when is|next |last )\b", re.I),
    ),
    (
        re.compile(r"\b(battery|how much (juice|charge|power)|how (charged|much battery)|battery (level|status|life|percent))\b", re.I),
        _answer_battery,
        # Exclude phone/device battery queries
        re.compile(r"\b(phone|iphone|ipad|airpods|watch|mouse|keyboard)\b", re.I),
    ),
    (
        re.compile(r"\b(wifi|wi-fi|am i (connected|online)|(my |the |my current )?(ip address|ip)|internet connection|network status|what.{0,10}my ip)\b", re.I),
        _answer_wifi,
        None,
    ),
]


def check_fast_path(user_message: str) -> str | None:
    """
    Check if the message can be answered without any LLM or API call.
    Returns the answer string if matched, None otherwise.
    """
    for pattern, handler, exclusion in _FAST_PATHS:
        if not pattern.search(user_message):
            continue
        if exclusion and exclusion.search(user_message):
            continue
        result = handler(user_message)
        if result:
            logger.info("Fast-path fired for: %s", user_message[:60])
            return result
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Layer 3 — LLM output cache
# ─────────────────────────────────────────────────────────────────────────────

# Noise words stripped before building the cache key
_NOISE_RE = re.compile(
    r"\b(hey|iris|please|quickly|can you|could you|just|um|uh|yo|"
    r"tell me|what is|what's|whats|what are|how do|how does|"
    r"do you know|is there|are there|i want to know|i need to know)\b",
    re.I,
)


def _normalize(msg: str) -> str:
    """Reduce a query to its semantic core for stable cache keying."""
    s = msg.lower().strip()
    s = _NOISE_RE.sub("", s)
    s = re.sub(r"[^\w\s]", "", s)
    return " ".join(s.split())


# Category → TTL mapping (first match wins, seconds)
_TTL_RULES: list[tuple[re.Pattern, int]] = [
    (re.compile(r"\b(who is|who was|biography|born in|founded by|invented by|history of|inventor of|creator of)\b", re.I), 3600),
    (re.compile(r"\b(define|definition of|what does .{1,30} mean|meaning of|what is a |what are )\b", re.I), 3600),
    (re.compile(r"\b(how do (i|you)|how does|explain|tutorial|steps to|how to|walk me through)\b", re.I), 1800),
    (re.compile(r"\b(storage|disk space|free space|ram|memory usage|cpu|uptime|running apps)\b", re.I), 300),
    (re.compile(r"\b(weather|temperature|forecast|rain|snow|humidity|wind)\b", re.I), 900),
]
_DEFAULT_TTL = 0  # Don't cache unless a rule matches


def _get_ttl(user_message: str) -> int:
    for pattern, ttl in _TTL_RULES:
        if pattern.search(user_message):
            return ttl
    return _DEFAULT_TTL


def llm_cache_get(user_message: str) -> str | None:
    """Return a cached LLM response if one exists and is still valid."""
    if _get_ttl(user_message) <= 0:
        return None
    key = "llm:" + _normalize(user_message)
    hit = _get(key)
    if hit:
        logger.info("LLM cache hit (TTL=%ds): %s", _get_ttl(user_message), user_message[:60])
    return hit


def llm_cache_set(user_message: str, response: str) -> None:
    """Cache an LLM response if the query category warrants it."""
    ttl = _get_ttl(user_message)
    if ttl <= 0 or not response:
        return
    key = "llm:" + _normalize(user_message)
    _set(key, response, ttl)
    logger.info("LLM response cached (TTL=%ds): %s", ttl, user_message[:60])
