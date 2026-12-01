"""Context building for LLM prompts — time, rules, memories, mood, session context."""

import logging
import re
from datetime import datetime
from daily_context import get_daily_summary
from interaction_context import get_recent_action_context
from memory import get_rules_block, retrieve_memory
from personality import detect_mood, MOOD_ADDONS
from screen_state_context import get_screen_context_string
from session_tracker import get_context_string

# Lazy import to avoid circular dependency
_task_context_module = None

def _get_task_context_module():
    global _task_context_module
    if _task_context_module is None:
        try:
            from autonomy import task_context as _task_context_module
        except ImportError:
            pass
    return _task_context_module

logger = logging.getLogger("iris.context_builder")

# Skip memory retrieval for short/command-style queries — saves ~200ms
_MEMORY_SKIP_PATTERNS = [
    "what time", "what day", "what's today", "battery", "volume", "brightness",
    "wifi", "bluetooth", "screenshot", "open ", "play ", "pause", "skip",
    "turn on", "turn off", "set a timer", "set the", "remind me",
    "dnd", "do not disturb", "lights", "light",
]
_ACTIVE_TASK_CONTEXT_RE = re.compile(
    r"\b(continue|keep\s+going|resume|go\s+ahead|task\s+status|what(?:'s|\s+is)\s+the\s+task|where\s+are\s+we|task\s+progress|approve|approved|deny|denied|cancel\s+the\s+task|stop\s+the\s+task)\b",
    re.I,
)

def needs_memory(user_message):
    """Determine if memory retrieval is needed for this message."""
    return (
        len(user_message.split()) >= 4
        and not any(p in user_message.lower() for p in _MEMORY_SKIP_PATTERNS)
   )


def build_classifier_context():
    """Build a compact context block for fast domain classification and tool routing."""
    blocks = []

    screen_ctx = get_screen_context_string()
    if screen_ctx:
        blocks.append(screen_ctx)

    daily_summary = get_daily_summary()
    if daily_summary:
        blocks.append(f"TODAY SO FAR: {daily_summary}")

    recent_action_ctx = get_recent_action_context(max_age_seconds=90.0)
    if recent_action_ctx:
        blocks.append(recent_action_ctx)

    return "\n".join(blocks)


def _should_include_active_task_context(user_message: str) -> bool:
    return bool(_ACTIVE_TASK_CONTEXT_RE.search((user_message or "").strip()))


def build_context(user_message, relevant_memories=""):
    """Build context string for LLM prompt."""
    blocks = []

    live_context = build_classifier_context()
    if live_context:
        blocks.append(live_context)
    
    # Active task context (if any)
    task_ctx_module = _get_task_context_module()
    if task_ctx_module and _should_include_active_task_context(user_message):
        try:
            from autonomy import task_store
            active_task = task_store.get_current_active_task()
            if active_task:
                task_ctx = task_ctx_module.build_active_task_context(active_task)
                if task_ctx:
                    blocks.append(task_ctx)
        except Exception:
            pass
    
    session_ctx = get_context_string()
    if session_ctx:
        blocks.append(
            "SESSION STATE (use this to stay grounded in what is already open and what the user was just doing): "
            + session_ctx
        )
     
    # Current time
    current_time = datetime.now().strftime("%I:%M %p, %A, %B %d, %Y")
    blocks.append(f"CURRENT DATE AND TIME: {current_time}.")
     
    # Rules block
    rules_block = get_rules_block()
    if rules_block:
        blocks.append(rules_block)
     
    # Memories
    if relevant_memories:
        blocks.append(
            f"{relevant_memories}\nWeave relevant memories in naturally — like you just remember them, not like you're reading from a file."
        )
     
    # Mood
    mood = detect_mood(user_message)
    mood_addon = MOOD_ADDONS.get(mood, "")
    if mood_addon:
        blocks.append(mood_addon.strip())
        logger.info("Iris mood: %s", mood)

    return "\n\n".join(block for block in blocks if block)
