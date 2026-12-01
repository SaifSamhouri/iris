import json
import logging
import os
import re
import threading
import time

from dotenv import load_dotenv

from autonomy.task_controller import TaskController
from autonomy.task_context import build_active_task_context
from autonomy import task_store
from capabilities.browser import extract_requested_website_url
from capabilities.common import safe_groq_completion
from context_builder import build_classifier_context, build_context, needs_memory
from daily_context import record_conversation
from interaction_context import last_used_computer_control_tool, record_tool_turn
import legacy_runtime
from llm_client import _DSML_BLOCK_RE, _stream_with_fallback, call_claude_reasoning, call_deepseek, call_with_fallback, call_with_fast_fallback, call_with_tools
from logging_utils import configure_logging
from memory import add_rule, cleanup_old_memories, load_recent_context, retrieve_memory, save_memory
from oauth_manager import oauth_action
from personality import IRIS_PERSONALITY, route
from response_cache import check_fast_path
from session_tracker import start_tracking
from system_control import start_smart_reply_monitor
from tool_dispatcher import execute_tool_calls as _dispatch_execute_tool_calls
from tool_registry import get_tool_definitions, get_tool_response_mode
from world_model import get_world_model_context

load_dotenv()

configure_logging()
logger = logging.getLogger("iris.brain")

conversation_history = []

# Set when Spotlight is opened so the next "search for X" command types into it
_spotlight_open = threading.Event()

# Task controller for autonomous execution
_task_controller = TaskController()

# Restore active tasks from disk on startup
task_store.restore_active_tasks_from_disk()

TOOL_INSTRUCTIONS = """
You are Iris. Use your capabilities the way a person with those abilities naturally would — don't match phrases to tools. Understand what Saif wants and do it. If he says "shoot my mom a text," you know what that means. If he says "what's the vibe outside," you know he means weather. If he says "kill the music," you know he means pause. If he says "open YouTube," you know whether he means the site or the app from context. Reason about intent, then act.

You have access to structured tools for device control and live data.

Use tools when the user asks you to:
- send or read messages
- read or change calendar and reminders
- control lights
- fetch live weather or current web information
- search the news, headlines, or current events
- generate a morning briefing
- control the browser, files, Mac apps, screenshots, audio, dark mode, bluetooth, or voice speed
- inspect system status like storage, memory, CPU, uptime, open apps, or network speed

CRITICAL — NEVER HALLUCINATE ACTIONS. If you do not call a tool, you did NOT perform the action. These rules are absolute:
- "turn the volume to 30" → MUST call set_volume. Do not say you turned it up without calling the tool.
- "turn on dark mode" → MUST call set_dark_mode.
- "close this tab" / "exit YouTube" / "close this window" → MUST call close_tab.
- "open Spotify" / "open Word" / "launch Chrome" → MUST call open_application.
- "show me what I'm looking at" / "what's on my screen" / "read this" → MUST call analyze_screen.
- "click X" / "tap X" / "hit X" / "press X" → MUST call click_element.
- "scroll down" / "scroll to the bottom" / "pull it down" → MUST call scroll_screen.
- "copy this" / "select all and copy" → MUST call perform_ui_action.
- "type X" / "write X" / "enter X" → MUST call type_text or perform_ui_action.
- "get Jake back" / "hit someone up" / "let them know" → MUST call send_message.
- "kill the distractions" / "focus mode" / "don't disturb me" → MUST call set_do_not_disturb.
- "remind me before X" / "don't let me forget X" → MUST call add_reminder.
- "set a timer for X" / "remind me in X minutes" / "timer for X" → MUST call set_timer. Never say you set a timer without calling the tool.
- "cancel the timer" → MUST call cancel_timer.
- "how much time is left" → MUST call get_timers.
- "verify you are human" / "click the checkbox" → MUST call click_element.
- "compose an email" / "write a draft" / "new email" → MUST call open_url to open Gmail compose.
- "open a word document" / "open Word" → MUST call open_application(name="Microsoft Word").
- Never default to "I can't do that" for a computer task if screen, browser, app, or system control could handle it. Check those paths first.
- Only say you can't do it when there is a real limit: missing permissions, missing credentials, no matching tool, or the action is genuinely outside your reach.

COMPUTER CONTROL — You can directly control the Mac's screen, mouse, and keyboard:
- Single-step actions (one click, one keystroke, one scroll) → use the specific tool directly: click_element, type_text, scroll_screen, press_key, press_hotkey.
- Prefer the most reliable high-level tool first. Simple website opens should use open_url, YouTube searches should use search_youtube, and Gmail compose should use open_url.
- If opening a website is only the first step and Iris must continue autonomously inside the site — for example find something, search, click through pages, log in, fill forms, submit, or complete a multi-step browser workflow — prefer start_autonomous_task instead of open_url.
- Use execute_screen_task for multi-step screen workflows on the current desktop or native apps when there is not already a more reliable direct tool path. For web-first browser tasks, prefer start_autonomous_task over execute_screen_task.
- Examples:
  - "click the search bar" → click_element(description="search bar")
  - "type my email address" → type_text(text="__IRIS_USER_EMAIL__")
  - "hit enter" / "press escape" → press_key(key="enter" or "escape")
  - "cmd+c" / "command c" / "copy that" → press_hotkey(key="c", modifiers=["command"])
  - "cmd+shift+s" → press_hotkey(key="s", modifiers=["command", "shift"])
  - "go to YouTube and search Detroit Lions" → search_youtube(query="Detroit Lions")
  - "open github.com" → open_url(url="https://github.com")
  - "go to github.com and find trending Python repos" → start_autonomous_task(goal="go to github.com and find trending Python repos")
  - "log me into GitHub" → start_autonomous_task(goal="log me into github.com")
  - "fill in the form with my name and email" → start_autonomous_task(goal="fill in the form with my name and email")
  - "click Compose and write an email to Jake saying I'm on my way" → start_autonomous_task(goal="click Compose and write an email to Jake saying I'm on my way")
 - You receive live screen context and recent action context on every turn. Use it. Do not treat each command like a cold start.
 - Never narrate what you're about to do. Just call the tool.

CRITICAL: When a request contains multiple actions, call ALL tools in a single response.
- "find X and open it" → call find_files AND open_file together
- "take a screenshot and tell me what's on my screen" → call take_screenshot AND analyze_screen together
- "open Gmail and read my last message from Mom" → call open_url AND read_last_message together
- "select all and copy" → call perform_ui_action(select all) AND perform_ui_action(copy) together
- Never call just one tool when the user asked for two things.

For weather, prefer `get_weather`.
For news, headlines, current events, sports scores, or any real-time web info, use `search_web`.
- "fill in", "add numbers to", "update the document", "edit the file" → MUST call create_or_edit_word_doc or create_or_edit_excel_doc. Never say you edited a file without calling the tool.
- "transfer to Excel", "put in a spreadsheet", "convert to Excel" → MUST call transfer_doc_to_excel.
- If you cannot find the right tool for an edit request, say "I'm not sure how to do that" — never pretend you did it.

If the user is just chatting, asking for advice, or asking for analysis that does not require tools, answer directly without calling tools.
When tool results are present, summarize them naturally and do not mention tool names, JSON, or internal plumbing.
""".strip().replace("__IRIS_USER_EMAIL__", os.getenv("IRIS_USER_EMAIL", "you@example.com"))

RULE_TRIGGERS = [
    "stop mentioning", "don't mention", "never mention",
    "always remember", "remember that", "don't ever",
    "never say", "stop saying", "i told you to",
    "don't bring up", "stop bringing up",
]

_SENTENCE_SPLIT_RE = re.compile(r'(?<=[.!?])\s+')
_TOOL_DEFINITIONS = get_tool_definitions()
_TOOL_DEF_BY_NAME = {
    tool["function"]["name"]: tool
    for tool in _TOOL_DEFINITIONS
}
_WRITE_TOOLS = {
    "create_or_edit_word_doc",
    "create_or_edit_excel_doc",
    "transfer_doc_to_excel",
    "write_file",
}
_RECENT_COMPUTER_CONTROL_TOOLS = {
    "click_element",
    "type_text",
    "scroll_screen",
    "press_key",
    "press_hotkey",
    "perform_ui_action",
    "execute_screen_task",
    "open_application",
    "open_url",
    "spotlight_search",
    "click_button",
    "click_menu_item",
    "set_text_field_by_name",
    "double_click",
    "right_click",
    "drag_to",
    "click_accessible",
}

# ── Deterministic pre-routing patterns ──────────────────────────────────────
# Dark mode
_DARK_MODE_ON_RE = re.compile(
    r'\b(turn\s+on|enable|activate|switch\s+to|use)\b.*(dark\s+mode|dark\s+theme)', re.I
)
_DARK_MODE_OFF_RE = re.compile(
    r'\b(turn\s+off|disable|deactivate|switch\s+off)\b.*(dark\s+mode|dark\s+theme)'
    r'|'
    r'\b(turn\s+on|enable|switch\s+to|use)\b.*(light\s+mode|light\s+theme)',
    re.I,
)

# Do Not Disturb
_DND_ON_RE = re.compile(
    r'\b(turn\s+on|enable|activate|start)\b.*(do\s+not\s+disturb|dnd|focus\s+mode)', re.I
)
_DND_OFF_RE = re.compile(
    r'\b(turn\s+off|disable|deactivate|stop|end)\b.*(do\s+not\s+disturb|dnd|focus\s+mode)', re.I
)

# YouTube search — extract query
_YT_SEARCH_FOR_RE = re.compile(r'\bsearch\s+youtube\s+for\s+(.+)', re.I)
_YT_FIND_ON_RE = re.compile(r'\b(?:find|look\s+up|search\s+for)\s+(.+?)\s+on\s+youtube\b', re.I)
_YT_PLAY_ON_RE = re.compile(r'\bplay\s+(.+?)\s+on\s+youtube\b', re.I)
_YT_GO_AND_SEARCH_RE = re.compile(r'\b(?:go\s+to|open)\s+youtube(?:\.com)?\s+(?:and|then)\s+search(?:\s+for)?\s+(.+)', re.I)

# Close tab
_CLOSE_TAB_RE = re.compile(
    r'\b(close\s+(this\s+|the\s+)?(tab|browser\s+tab)|exit\s+(youtube|chrome|the\s+tab|this\s+tab))\b',
    re.I,
)

# Cancel current computer-use task
_CANCEL_SCREEN_TASK_RE = re.compile(
    r"^(?:stop|cancel|abort|never\s+mind|stop\s+what\s+you[''`]?re\s+doing|cancel\s+that|abort\s+that)\b",
    re.I,
)

# Lights — on/off/dim/bright (only when NOT talking about display modes)
_LIGHT_ON_RE = re.compile(
    r'\b(turn\s+on|switch\s+on|put\s+on)\b.*(light|lights|lamp)\b'
    r'|\b(turn|switch|flip|put)\b.*(light|lights|lamp)\b.*(on|back\s+on)\b'
    r'|\b(?:the\s+)?(lights?|lamp)\s+back\s+on\b'
    r'|\bput\s+(?:them|it)\s+back\s+on\b'
    r'|\b(?:lights?|lamp)\s+on\b',
    re.I,
)
_LIGHT_OFF_RE = re.compile(
    r'\b(turn\s+off|switch\s+off|cut\s+the|shut\s+off)\b.*(light|lights|lamp)\b'
    r'|\b(turn|switch|flip)\b.*(light|lights|lamp)\b.*\boff\b'
    r'|\bturn\s+(?:them|it)\s+off\b'
    r'|\bswitch\s+(?:them|it)\s+off\b'
    r'|\b(?:lights?|lamp)\s+off\b',
    re.I,
)
_LIGHT_DIM_RE = re.compile(r'\b(dim|lower)\b.*(light|lights|lamp)\b', re.I)
_LIGHT_BRIGHT_RE = re.compile(r'\b(brighten|full\s+brightness|max\s+brightness|make\s+it\s+bright)\b.*(light|lights|lamp)\b|\bbrighten\s+(?:the\s+)?(light|lights|lamp)\b', re.I)

# Volume — explicit level, mute, delta
_VOLUME_LEVEL_RE = re.compile(
    r'\b(?:set\s+(?:the\s+)?volume\s+to|volume\s+(?:to|at)|turn\s+(?:the\s+)?volume\s+to)\s+(\d+)',
    re.I,
)
_VOLUME_MUTE_RE = re.compile(r'\b(mute|silence\s+(?:it|the|audio|sound))\b', re.I)
_VOLUME_UNMUTE_RE = re.compile(r'\b(unmute|un-mute|off\s+mute)\b', re.I)
_VOLUME_UP_RE = re.compile(r'\b(turn\s+up|raise|increase|crank\s+up|bump\s+up)\b.*(volume|sound|audio)\b', re.I)
_VOLUME_DOWN_RE = re.compile(r'\b(turn\s+down|lower|decrease|reduce)\b.*(volume|sound|audio)\b', re.I)


_CONJUNCTION_RE = re.compile(r'\b(and|then|also|plus|as well)\b', re.I)

# Media control — stop/pause/skip/play music
_MEDIA_STOP_RE = re.compile(
    r'\b(?:kill|stop|pause|cut|end|halt)\s+(?:the\s+)?(?:music|song|audio|tunes|track|playback|sound)\b',
    re.I,
)
_MEDIA_PLAY_RE = re.compile(
    r'\b(?:resume|unpause)\s+(?:the\s+)?(?:music|song|audio|tunes|track|playback)\b',
    re.I,
)
_MEDIA_NEXT_RE = re.compile(
    r'\b(?:next\s+(?:song|track)|skip\s+(?:this\s+)?(?:song|track)?)\b',
    re.I,
)

# Timer — set, cancel, check
_TIMER_SET_RE = re.compile(
    r'\b(?:set\s+(?:a\s+)?timer|timer\s+for|start\s+(?:a\s+)?timer)\b'
    r'|\bremind\s+me\s+in\b'
    r'|\bin\s+\d+\s+(?:hour|minute|min|second|sec)',
    re.I,
)
_TIMER_CANCEL_RE = re.compile(
    r'\b(?:cancel|stop|clear|delete|remove)\s+(?:the\s+|my\s+)?timer\b',
    re.I,
)
_TIMER_CHECK_RE = re.compile(
    r'\b(?:how\s+(?:much\s+)?time\s+(?:is\s+)?(?:left|remaining)|what(?:\'s|\s+is)\s+(?:my\s+)?timer|check\s+(?:the\s+)?timer)\b',
    re.I,
)

# "darker" mood — dark mode ON + volume down (e.g. "set the mood darker and quieter")
_MOOD_DARK_RE = re.compile(
    r'\b(?:set\s+the\s+mood\s+darker|make\s+it\s+darker\s+and\s+quieter|darker\s+and\s+quieter)\b',
    re.I,
)

# Summarize conversation — extract contact name
_SUMMARIZE_CONVO_RE = re.compile(
    r'\b(?:summarize|recap|sum\s+up)\s+(?:my\s+)?(?:conversation|chat|messages?|thread)\s+(?:with\s+)(\w+)\b',
    re.I,
)

# Double-click — unambiguous, always maps to double_click tool
_DOUBLE_CLICK_RE = re.compile(
    r'^(?:(?:can\s+you|please|hey\s+iris,?\s*)?\s*)?'
    r'double[\s\-]?click(?:\s+on)?\s+'
    r'(?:the\s+|a\s+|an\s+|my\s+)?(.+)$',
    re.I,
)

# Keyboard shortcuts — must be checked BEFORE _CLICK_RE since "hit" also matches clicks
# Handles: "hit command space", "press cmd+c", "hit ctrl+shift+t", "cmd c", "command space"
_HOTKEY_RE = re.compile(
    r'^(?:(?:can\s+you|please|hey\s+iris,?\s*)?\s*)?'
    r'(?:press|hit|hold|do)\s+'
    r'(?P<mods>(?:(?:cmd|command|ctrl|control|opt|option|alt|shift|super|win)\s*[+\s]\s*)+)'
    r'(?P<key>[a-z0-9]|\w+)\s*$',
    re.I,
)
# Also matches shorthand like "cmd+c", "ctrl+shift+t" without a verb
_HOTKEY_BARE_RE = re.compile(
    r'^(?P<mods>(?:(?:cmd|command|ctrl|control|opt|option|alt|shift)\s*[+]\s*)+)'
    r'(?P<key>[a-z0-9])\s*$',
    re.I,
)

_MOD_MAP = {
    "cmd": "command", "command": "command",
    "ctrl": "control", "control": "control",
    "opt": "option",  "option": "option", "alt": "option",
    "shift": "shift",
}

def _parse_hotkey(msg: str):
    """Return (key, modifiers) from a hotkey string, or None if not a hotkey."""
    for pattern in (_HOTKEY_RE, _HOTKEY_BARE_RE):
        m = pattern.match(msg.strip())
        if m:
            mods_raw = re.split(r'[\s+]+', m.group("mods").strip(" +"))
            mods = [_MOD_MAP[w.lower()] for w in mods_raw if w.lower() in _MOD_MAP]
            key = m.group("key").lower().strip()
            if mods and key:
                return key, mods
    return None

# Click — extract description directly, never let LLM hallucinate a cached result
# Handles: "click X", "click on X", "can you click X", "please click X", "click my X"
_CLICK_RE = re.compile(
    r'^(?:(?:can\s+you|please|hey\s+iris,?\s*)?(?:\s+)?)'
    r'(?:click(?:\s+on)?|tap|select|hit)\s+'
    r'(?:the\s+|a\s+|an\s+|my\s+|on\s+)?(.+)$',
    re.I,
)

# Full screen — Ctrl+Cmd+F is the macOS shortcut, always unambiguous
_FULL_SCREEN_RE = re.compile(
    r'\b(?:(?:make\s+(?:this\s+|the\s+)?window|go|enter|put\s+(?:it\s+)?(?:in(?:to)?)?)\s+)?full[\s\-]?screen\b'
    r'|\bfull[\s\-]?screen\s+(?:mode|this|it|the\s+window)\b'
    r'|\bmaximize\s+(?:the\s+)?window\b',
    re.I,
)

# Exit full screen
_EXIT_FULL_SCREEN_RE = re.compile(
    r'\b(?:exit|leave|escape|get\s+out\s+of)\s+full[\s\-]?screen\b'
    r'|\bun(?:full[\s\-]?screen|maximize)\b',
    re.I,
)

# Scroll — completely unambiguous, never needs LLM
# Catches: "scroll down", "scroll to the bottom", "pull to the bottom", "pull it down"
_SCROLL_DOWN_RE = re.compile(
    r'\bscroll\s+(?:the\s+(?:page\s+)?)?down\b'
    r'|\bscroll\s+(?:all\s+the\s+way\s+)?(?:to\s+the\s+)?bottom\b'
    r'|\bpull\s+(?:it\s+)?(?:(?:all\s+the\s+way\s+)?(?:to\s+the\s+)?)?(?:down|bottom)\b'
    r'|\bgo\s+(?:all\s+the\s+way\s+)?(?:to\s+the\s+)?bottom\b',
    re.I,
)
_SCROLL_UP_RE = re.compile(
    r'\bscroll\s+(?:the\s+(?:page\s+)?)?up\b'
    r'|\bscroll\s+(?:all\s+the\s+way\s+)?(?:to\s+the\s+)?top\b'
    r'|\bpull\s+(?:it\s+)?(?:(?:all\s+the\s+way\s+)?(?:to\s+the\s+)?)?(?:up|top)\b'
    r'|\bgo\s+(?:all\s+the\s+way\s+)?(?:to\s+the\s+)?top\b',
    re.I,
)
_SCROLL_LEFT_RE = re.compile(r'\bscroll\s+(?:left|to\s+the\s+left)\b', re.I)
_SCROLL_RIGHT_RE= re.compile(r'\bscroll\s+(?:right|to\s+the\s+right)\b', re.I)
_SCROLL_A_LOT_RE= re.compile(r'\b(a\s+lot|way\s+down|way\s+up|all\s+the\s+way|to\s+the\s+bottom|to\s+the\s+top|bottom|top)\b', re.I)

# Slang patterns for analyze_screen — deterministically mapped, not left to the LLM
# Morning briefing slang
_BRIEFING_RE = re.compile(
    r'\b(?:brief\s+me(?:\s+on\s+today)?|morning\s+brief(?:ing)?|give\s+me\s+(?:the\s+)?(?:morning\s+)?rundown)\b',
    re.I,
)
# Calendar query patterns — route to get_calendar, not morning_briefing
_CALENDAR_TODAY_RE = re.compile(
    r'\b(?:what\s+do\s+i\s+have\s+(?:today|going\s+on\s+today)|what(?:\'s|\s+is)\s+(?:on\s+)?(?:my\s+)?(?:today\'s\s+)?(?:calendar|agenda|schedule)|show\s+(?:me\s+)?(?:my\s+)?(?:today\'s?\s+)?(?:calendar|agenda|schedule)(?:\s+for\s+today)?)\b',
    re.I,
)
_CALENDAR_NEXT_RE = re.compile(
    r'\b(?:what(?:\'s|\s+is)\s+(?:my\s+)?next\s+(?:event|meeting|appointment)|when(?:\'s|\s+is)\s+(?:my\s+)?next\s+(?:event|meeting|appointment)|next\s+(?:event|meeting|appointment)\s+on\s+my\s+calendar)\b',
    re.I,
)

# Open known app by name — always use open_application, not open_url
_OPEN_APP_RE = re.compile(
    r'^(?:open|launch|start)\s+(?:up\s+)?(?:the\s+)?(chrome|safari|firefox|finder|terminal|spotify|slack|zoom|figma|xcode|vscode|vs\s+code|notion|discord|telegram|whatsapp|messages|facetime|mail|calendar|notes|reminders|music|podcasts|maps|photos|word|microsoft\s+word|excel|microsoft\s+excel|powerpoint|microsoft\s+powerpoint|pages|numbers|keynote|outlook|preview|textedit|activity\s+monitor|iterm|iterm2)\s*$',
    re.I,
)

# Open a word/excel/powerpoint document — even with extra words after
_OPEN_OFFICE_DOC_RE = re.compile(
    r'^(?:open|launch|start|create|new)\s+(?:up\s+)?(?:a\s+|an?\s+)?(?:new\s+)?(word|microsoft\s+word|excel|spreadsheet|powerpoint|presentation|pages|numbers|keynote)\s+(?:doc(?:ument)?|file|sheet|spreadsheet|presentation|doc)?\b',
    re.I,
)
_OFFICE_APP_MAP = {
    "word": "Microsoft Word", "microsoft word": "Microsoft Word",
    "excel": "Microsoft Excel", "spreadsheet": "Microsoft Excel",
    "powerpoint": "Microsoft PowerPoint", "presentation": "Microsoft PowerPoint",
    "pages": "Pages", "numbers": "Numbers", "keynote": "Keynote",
}

# Compose email — open Gmail compose page
_COMPOSE_EMAIL_RE = re.compile(
    r'\b(?:compose|draft|write|start|open)\s+(?:a\s+|an?\s+)?(?:new\s+)?(?:email|mail|message|draft)\b'
    r'|\bnew\s+email\b'
    r'|\bwrite\s+an?\s+email\b',
    re.I,
)

# Close this/that window, file, tab, or app
_CLOSE_THIS_RE = re.compile(
    r'\b(?:close|exit|dismiss|get\s+rid\s+of)\s+(?:this|that|the|it)\b'
    r'|\bclose\s+(?:this|that|the)?\s*(?:window|tab|file|app|application|thing)\b',
    re.I,
)

# Select all and copy
_SELECT_COPY_RE = re.compile(
    r'\b(?:select\s+(?:all|everything)(?:\s+(?:and|then|&))?\s+(?:copy|copy\s+it)?'
    r'|copy\s+(?:all|everything)(?:\s+of\s+it)?'
    r'|copy\s+all\s+the\s+(?:text|content))\b',
    re.I,
)

_ANALYZE_SCREEN_RE = re.compile(
    r"(?:"
    r"show\s+me\s+what\s+i(?:')?m\s+looking\s+at"
    r"|what\s+(?:am\s+i|are\s+we)\s+looking\s+at"
    r"|what(?:')?s\s+on\s+my\s+screen"
    r"|look\s+at\s+my\s+screen"
    r"|read\s+my\s+screen"
    r"|what(?:')?s\s+this|does\s+this\s+say"
    r"|describe\s+what\s+i(?:')?m\s+seeing"
    r")",
    re.I,
)

# Multi-step screen task patterns — route to execute_screen_task executor
_SCREEN_TASK_LOGIN_RE = re.compile(
    r'\b(log\s+me\s+in(?:to)?|sign\s+me\s+in(?:to)?|log\s+in(?:to)?\s+(?:my\s+)?|sign\s+in(?:to)?\s+(?:my\s+)?)\s*\b',
    re.I,
)
_SCREEN_TASK_MULTI_RE = re.compile(
    r'\b(?:open|go\s+to|navigate\s+to)\b.+\b(?:and|then)\b.+\b(?:click|press|tap|type|fill|enter|submit|search|find|scroll|drag|select)\b',
    re.I,
)

# DND slang patterns — also used in conjunction handling
_DND_SLANG_RE = re.compile(
    r"(?:"
    r"kill\s+the\s+distractions?"
    r"|don(?:')?t\s+disturb\s+me"
    r"|i\s+need\s+to\s+focus"
    r"|focus\s+mode\s+on"
    r"|enable\s+focus"
    r"|no\s+distractions?"
    r")",
    re.I,
)
_REFERENTIAL_CONTROL_RE = re.compile(
    r'^(?:search\s+(?:for\s+)?|find\s+|open\s+|click\s+|tap\s+|press\s+|hit\s+|type\s+|scroll\s+|select\s+|close\s+|go\s+back\b|enter\b|submit\b)'
    r'|\b(?:this|that|it|there|here|on\s+screen|in\s+this)\b',
    re.I,
)
_SENTENCE_SPLIT_RE = re.compile(r'(?<=[.!?])\s+')


def _split_sentences(text: str):
    return [p.strip() for p in _SENTENCE_SPLIT_RE.split(text or "") if p.strip()]


def _build_forced_tool_selection(tool_name: str, args: dict) -> dict:
    """Return a selection dict with a single forced tool call — same shape as call_with_tools."""
    return {
        "content": "",
        "tool_calls": [
            {
                "id": f"forced_{tool_name}",
                "type": "function",
                "function": {
                    "name": tool_name,
                    "arguments": json.dumps(args),
                },
            }
        ],
        "finish_reason": "tool_calls",
        "provider": "deterministic",
    }


def _build_forced_multi_tool_selection(*tool_calls: tuple) -> dict:
    """Return a selection dict with multiple forced tool calls.
    Each element of tool_calls is a (tool_name, args_dict) tuple.
    """
    return {
        "content": "",
        "tool_calls": [
            {
                "id": f"forced_{name}_{i}",
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(args)},
            }
            for i, (name, args) in enumerate(tool_calls)
        ],
        "finish_reason": "tool_calls",
        "provider": "deterministic",
    }


def _deterministic_route(user_message):
    """Return a forced tool-call response for unambiguous commands, or None to fall through to LLM."""
    msg = user_message.strip()
    # Strip leading correction words so "no, make the story longer" routes the same as "make the story longer"
    msg = re.sub(r'^(?:no|nope|wait|actually|sorry|hmm|never\s+mind|i\s+meant)[,\s]+', '', msg, flags=re.I).strip()
    msg_lower = msg.lower()

    # Spotlight context: if Spotlight was just opened, "search for X" / "find X" / "open X" types into it
    if _spotlight_open.is_set():
        _spotlight_open.clear()
        m = re.match(r'^(?:search\s+(?:for\s+)?|find\s+|open\s+)(.+)$', msg_lower)
        if m:
            query = m.group(1).strip()
            print(f'[Route] spotlight-context → spotlight_search("{query}")', flush=True)
            return _build_forced_tool_selection("spotlight_search", {"query": query})

    # Cancel the current screen task only when one is active.
    if _CANCEL_SCREEN_TASK_RE.search(msg):
        try:
            from capabilities.screen_state import get_session
            if get_session() is not None:
                print("[Route] deterministic → cancel_screen_task()", flush=True)
                return _build_forced_tool_selection("cancel_screen_task", {})
        except Exception:
            pass

    # Multi-step screen tasks — must be checked BEFORE the conjunction bail-out
    # Login flows are the clearest case: "log me into gmail", "sign me into youtube"
    if _SCREEN_TASK_LOGIN_RE.search(msg) and any(
        kw in msg_lower for kw in ["gmail", "youtube", "twitter", "x.com", "instagram", "facebook", "github", "linkedin", "spotify", "netflix"]
    ):
        print(f'[Route] deterministic → execute_screen_task(goal="{msg[:60]}")', flush=True)
        return _build_forced_tool_selection("execute_screen_task", {"goal": msg, "app_hint": "Chrome"})

    # "open my word doc about X and edit/make it Y" → edit existing doc
    _TRANSFER_TO_EXCEL_RE = re.compile(
        r'\b(?:transfer|convert|put|move|copy|take|export)\b.+\b(?:to|into)\b.+\b(?:excel|spreadsheet|xlsx)\b'
        r'|\b(?:transfer|convert|put|move|export)\b.+\b(?:excel|spreadsheet)\b'
        r'|\bmake\s+(?:an?\s+)?excel\s+(?:sheet|spreadsheet|file)\s+(?:from|out\s+of|based\s+on)\b',
        re.I,
    )
    if _TRANSFER_TO_EXCEL_RE.search(msg):
        print(f'[Route] deterministic → transfer_doc_to_excel [LLM will extract args]', flush=True)
        return None

    _EDIT_WORD_DOC_RE = re.compile(
        r'\bopen\s+(?:my\s+|the\s+)?(?:word\s+doc(?:ument)?|\.docx)\s+(?:about|called|named|titled|on|for)\s+(.+?)\s+(?:and|then)\s+(.+)',
        re.I,
    )
    # "open my grocery list and add 10 items" — named doc, requires "my"/"the" to avoid matching "open a word doc and..."
    _EDIT_NAMED_DOC_RE = re.compile(
        r'\bopen\s+(?:my|the)\s+(.+?(?:list|document|doc|file|notes?|draft|essay|report|resume|letter|spreadsheet|presentation)s?)\s+(?:and|then)\s+(.+)',
        re.I,
    )
    # "make the short story about the dog longer" — direct edit without "open"
    _DIRECT_EDIT_DOC_RE = re.compile(
        r'^(?:make|edit|update|fix|improve|expand|shorten|rewrite|reorganize|change|revise|clean\s+up)\s+'
        r'(?:my\s+|the\s+)?'
        r'(.+?(?:story|list|document|doc|file|notes?|draft|essay|report|resume|letter|spreadsheet|presentation|poem)s?'
        r'(?:\s+(?:about|of|called|named|on|for)\s+(?:\w+\s*){1,4})?)\s+'
        r'(.+)',
        re.I,
    )
    _EXCEL_HINT_RE = re.compile(r'\b(spreadsheet|excel|xlsx)\b', re.I)
    em = _EDIT_WORD_DOC_RE.search(msg) or _EDIT_NAMED_DOC_RE.search(msg) or _DIRECT_EDIT_DOC_RE.match(msg)
    if em:
        filename_hint = em.group(1).strip()
        edit_instruction = em.group(2).strip()
        tool = "create_or_edit_excel_doc" if _EXCEL_HINT_RE.search(filename_hint) else "create_or_edit_word_doc"
        print(f'[Route] deterministic → {tool}(edit, filename="{filename_hint[:30]}")', flush=True)
        return _build_forced_tool_selection(tool, {"instruction": edit_instruction, "filename": filename_hint})

    # "open a word document" / "open an excel spreadsheet" etc.
    # Must come before _SCREEN_TASK_MULTI_RE so "open a word doc and type X" gets app_hint
    _WRITE_INTENT_RE = re.compile(r'\b(write|type|put|add|insert|draft|create|generate)\b', re.I)
    m = _OPEN_OFFICE_DOC_RE.match(msg.strip())
    if m:
        key = m.group(1).strip().lower()
        app = _OFFICE_APP_MAP.get(key, "Microsoft Word")
        has_content = _CONJUNCTION_RE.search(msg) or re.search(r'\bwith\b', msg, re.I)
        if has_content and _WRITE_INTENT_RE.search(msg):
            if _CONJUNCTION_RE.search(msg):
                parts = re.split(r'\s+(?:and|then)\s+', msg, maxsplit=1, flags=re.I)
                write_part = parts[1].strip() if len(parts) > 1 else msg
            else:
                parts = re.split(r'\s+with\s+', msg, maxsplit=1, flags=re.I)
                write_part = ("write " + parts[1].strip()) if len(parts) > 1 else msg
            excel_apps = {"Microsoft Excel", "Numbers"}
            if app in excel_apps:
                print(f'[Route] deterministic → create_or_edit_excel_doc(instruction="{write_part[:50]}")', flush=True)
                return _build_forced_tool_selection("create_or_edit_excel_doc", {"instruction": write_part})
            else:
                print(f'[Route] deterministic → create_or_edit_word_doc(instruction="{write_part[:50]}")', flush=True)
                return _build_forced_tool_selection("create_or_edit_word_doc", {"instruction": write_part})
        print(f'[Route] deterministic → open_application(name="{app}") [office doc]', flush=True)
        return _build_forced_tool_selection("open_application", {"name": app})

    # Morning briefing
    if _BRIEFING_RE.search(msg):
        print("[Route] deterministic → morning_briefing()", flush=True)
        return _build_forced_tool_selection("morning_briefing", {})

    # Calendar queries — today's schedule or next event
    if _CALENDAR_TODAY_RE.search(msg):
        print("[Route] deterministic → get_calendar(timeframe='today')", flush=True)
        return _build_forced_tool_selection("get_calendar", {"timeframe": "today"})

    if _CALENDAR_NEXT_RE.search(msg):
        print("[Route] deterministic → get_calendar(timeframe='next')", flush=True)
        return _build_forced_tool_selection("get_calendar", {"timeframe": "next"})

    # Open known app by name
    m = _OPEN_APP_RE.search(msg)
    if m:
        app_raw = m.group(1).strip().lower()
        app = _OFFICE_APP_MAP.get(app_raw, app_raw.title().replace("Vs Code", "VS Code").replace("Vscode", "VS Code"))
        print(f'[Route] deterministic → open_application(name="{app}")', flush=True)
        return _build_forced_tool_selection("open_application", {"name": app})

    # Compose email — open Gmail compose
    if _COMPOSE_EMAIL_RE.search(msg) and not _CONJUNCTION_RE.search(msg):
        print("[Route] deterministic → open_url(gmail compose)", flush=True)
        return _build_forced_tool_selection("open_url", {"url": "https://mail.google.com/#compose"})

    # Close this/that window or tab
    if _CLOSE_THIS_RE.search(msg) and not _CONJUNCTION_RE.search(msg):
        print("[Route] deterministic → close_tab() [close this]", flush=True)
        return _build_forced_tool_selection("close_tab", {})

    # Select all and copy
    if _SELECT_COPY_RE.search(msg):
        print("[Route] deterministic → perform_ui_action(select all) + perform_ui_action(copy)", flush=True)
        return _build_forced_multi_tool_selection(
            ("perform_ui_action", {"action": "select", "target": "all"}),
            ("perform_ui_action", {"action": "copy", "target": ""}),
        )

    # "open gmail and check/read emails from [Name]" — open Gmail + search for sender
    # Only use read_last_message for person names (not orgs like "msu", "amazon", "professor")
    _GMAIL_READ_RE = re.compile(
        r'\b(?:pull\s+up|open|go\s+to)\s+gmail\b.+\b(?:read|check|show)\b.+\b(?:from|by)\s+(\w[\w\s]*?)(?:\s*$|\.)',
        re.I,
    )
    m = _GMAIL_READ_RE.search(msg)
    if m:
        contact = m.group(1).strip()
        # Check if it looks like a real person name (2+ words, or single capitalized word)
        # vs an org/keyword like "msu", "amazon", "my professor"
        words = contact.split()
        is_person = len(words) >= 2 or (len(words) == 1 and contact[0].isupper() and len(contact) > 3)
        if is_person:
            print(f'[Route] deterministic → open_url(mail.google.com) + read_last_message(contact="{contact}")', flush=True)
            return _build_forced_multi_tool_selection(
                ("open_url", {"url": "https://mail.google.com"}),
                ("read_last_message", {"contact": contact}),
            )
        else:
            # Org/keyword — open Gmail and search for it via Chrome
            search_url = f"https://mail.google.com/mail/u/0/#search/from%3A{contact.replace(' ', '+')}"
            print(f'[Route] deterministic → open Gmail search for "{contact}"', flush=True)
            return _build_forced_tool_selection("open_url", {"url": search_url})

    # "darker and quieter" mood — dark mode ON + volume down (must be before conjunction bail-out)
    if _MOOD_DARK_RE.search(msg):
        print("[Route] deterministic → set_dark_mode(True) + set_volume(delta=-15)", flush=True)
        return _build_forced_multi_tool_selection(
            ("set_dark_mode", {"enabled": True}),
            ("set_volume", {"delta": -15}),
        )

    # "quit [App] and open [App/URL]" — quit_application + open_url/open_application
    _QUIT_AND_OPEN_RE = re.compile(
        r'\bquit\s+(\w[\w\s]*?)\s+and\s+(?:open|go\s+to|launch)\s+(\w[\w\s]*?)(?:\s+app)?\s*$',
        re.I,
    )
    _WEB_SERVICES = {"youtube", "gmail", "netflix", "twitter", "instagram", "facebook",
                     "reddit", "twitch", "github", "linkedin", "amazon", "google"}
    m = _QUIT_AND_OPEN_RE.search(msg)
    if m:
        quit_app = m.group(1).strip().title()
        open_target = m.group(2).strip().lower()
        if open_target in _WEB_SERVICES:
            url_map = {
                "youtube": "https://youtube.com", "gmail": "https://mail.google.com",
                "netflix": "https://netflix.com", "twitter": "https://twitter.com",
                "instagram": "https://instagram.com", "facebook": "https://facebook.com",
                "reddit": "https://reddit.com", "twitch": "https://twitch.tv",
                "github": "https://github.com", "linkedin": "https://linkedin.com",
                "amazon": "https://amazon.com", "google": "https://google.com",
            }
            url = url_map.get(open_target, f"https://{open_target}.com")
            print(f'[Route] deterministic → quit_application("{quit_app}") + open_url("{url}")', flush=True)
            return _build_forced_multi_tool_selection(
                ("quit_application", {"name": quit_app}),
                ("open_url", {"url": url}),
            )

    # "open [URL], close the tab, and open [App]" — open_url + close_tab + open_application
    _OPEN_CLOSE_OPEN_APP_RE = re.compile(
        r'\bopen\s+(\S+)\s*,\s*close\s+(?:the\s+)?tab\s*,?\s*and\s+open\s+(\w[\w\s]*?)\s*$',
        re.I,
    )
    m = _OPEN_CLOSE_OPEN_APP_RE.search(msg)
    if m:
        url_part = m.group(1).strip().lower()
        app_part = m.group(2).strip().title()
        url_map = {
            "youtube": "https://youtube.com", "gmail": "https://mail.google.com",
            "netflix": "https://netflix.com", "twitter": "https://twitter.com",
            "instagram": "https://instagram.com", "reddit": "https://reddit.com",
            "twitch": "https://twitch.tv", "github": "https://github.com",
        }
        url = url_map.get(url_part, f"https://{url_part}.com" if "." not in url_part else url_part)
        print(f'[Route] deterministic → open_url("{url}") + close_tab() + open_application("{app_part}")', flush=True)
        return _build_forced_multi_tool_selection(
            ("open_url", {"url": url}),
            ("close_tab", {}),
            ("open_application", {"name": app_part}),
        )

    # Conjunction: "close tab and open [App]" — close_tab + open_application
    _CLOSE_AND_OPEN_APP_RE = re.compile(
        r'\bclose\s+(?:this\s+|the\s+)?tab\s+and\s+(?:open|launch|start)\s+(\w[\w\s]*?)(?:\s+app)?\s*$',
        re.I,
    )
    m = _CLOSE_AND_OPEN_APP_RE.search(msg)
    if m:
        app = m.group(1).strip().title()
        print(f'[Route] deterministic → close_tab() + open_application("{app}")', flush=True)
        return _build_forced_multi_tool_selection(
            ("close_tab", {}),
            ("open_application", {"name": app}),
        )

    # Skip deterministic routing for combined requests — let the LLM handle parallel tool calls
    # Exception: if DND slang or media stop appears in a conjunction, handle deterministically
    if _CONJUNCTION_RE.search(msg):
        if _YT_GO_AND_SEARCH_RE.search(msg):
            pass
        elif _DND_SLANG_RE.search(msg):
            print("[Route] conjunction+DND slang → injecting set_do_not_disturb domain", flush=True)
            return None
        # "X and kill/stop/pause the music" — pass the non-media part to LLM but inject media stop
        # We can't easily split the conjunction, so let the LLM handle the full message
        # but the media_stop pattern fires if it's the ONLY meaningful action after "and"
        elif _MEDIA_STOP_RE.search(msg) and re.search(
            r'\b(?:and|then)\s+(?:kill|stop|pause|cut|end|halt)\s+(?:the\s+)?(?:music|song|audio|tunes|track)\b',
            msg, re.I
        ):
            # The non-media part before "and" should still execute — return None for LLM to handle both
            # but inject mac_system so control_media is available
            print("[Route] conjunction+media stop → LLM handles both parts", flush=True)
            return None
        elif _CONJUNCTION_RE.search(msg):
            return None

    # Analyze screen — slang phrases the LLM misses
    if _ANALYZE_SCREEN_RE.search(msg):
        print("[Route] deterministic → analyze_screen", flush=True)
        return _build_forced_tool_selection("analyze_screen", {"query": "what is on the screen"})

    # DND slang (single-action, no conjunction)
    if _DND_SLANG_RE.search(msg):
        print("[Route] deterministic → set_do_not_disturb(enabled=True) [slang]", flush=True)
        return _build_forced_tool_selection("set_do_not_disturb", {"enabled": True})

    # "go back" — click the browser back button (prefer chrome_click_element when in browser context)
    if re.search(r'\bgo\s+back\b', msg, re.I):
        print("[Route] deterministic → click_element(browser back button)", flush=True)
        return _build_forced_tool_selection("click_element", {"description": "browser back button arrow in top left"})

    # Keyboard shortcuts — checked BEFORE _CLICK_RE since "hit" also matches clicks
    hotkey = _parse_hotkey(msg_lower)
    if hotkey:
        key, mods = hotkey
        print(f'[Route] deterministic → press_hotkey(key="{key}", modifiers={mods})', flush=True)
        return _build_forced_tool_selection("press_hotkey", {"key": key, "modifiers": mods})

    # Double-click — always maps to double_click tool, never left to LLM
    m_dc = _DOUBLE_CLICK_RE.match(msg.strip())
    if m_dc:
        description = m_dc.group(1).strip().rstrip(".!?,")
        app = None
        try:
            from capabilities.screen import get_frontmost_app
            app = get_frontmost_app() or "Finder"
        except Exception:
            app = "Finder"
        print(f'[Route] deterministic → double_click(app="{app}", element="{description}")', flush=True)
        return _build_forced_tool_selection("double_click", {"app_name": app, "element_name": description})

    # Click — extract description from the command, but let LLM choose between click_element, chrome_click_element, click_button
    # Only force deterministic routing for very simple click patterns; let LLM decide tool selection for complex cases
    m = _CLICK_RE.match(msg.strip())
    if m and not any(kw in msg_lower for kw in ["browser", "page", "website", "chrome", "safari", "web", "tab", "finder", "mail", "messages", "system settings"]):
        # For non-browser clicks, still use deterministic routing for simplicity
        description = m.group(1).strip().rstrip(".!?,")
        print(f'[Route] deterministic → click_element(description="{description}")', flush=True)
        return _build_forced_tool_selection("click_element", {"description": description})
    # For browser-related clicks, let LLM choose between chrome_click_element and click_element

    # Full screen — Ctrl+Cmd+F hotkey (macOS toggle), never send to execute_screen_task
    if _FULL_SCREEN_RE.search(msg):
        print("[Route] deterministic → press_hotkey(ctrl+cmd+f) [full screen]", flush=True)
        return _build_forced_tool_selection("press_hotkey", {"key": "f", "modifiers": ["control", "command"]})

    if _EXIT_FULL_SCREEN_RE.search(msg):
        print("[Route] deterministic → press_hotkey(ctrl+cmd+f) [exit full screen]", flush=True)
        return _build_forced_tool_selection("press_hotkey", {"key": "f", "modifiers": ["control", "command"]})

    # Scroll — let LLM choose between scroll_screen and scroll_down for native apps
    # Only force deterministic routing for non-app-specific scroll commands
    if _SCROLL_DOWN_RE.search(msg) and not any(kw in msg_lower for kw in ["in finder", "in mail", "in messages", "in safari", "in chrome", "in system settings", "webpage", "web page", "on this page"]):
        amount = 20 if _SCROLL_A_LOT_RE.search(msg) else 10
        print(f"[Route] deterministic → scroll_screen(down, {amount})", flush=True)
        return _build_forced_tool_selection("scroll_screen", {"direction": "down", "amount": amount})
    if _SCROLL_UP_RE.search(msg):
        amount = 20 if _SCROLL_A_LOT_RE.search(msg) else 10
        print(f"[Route] deterministic → scroll_screen(up, {amount})", flush=True)
        return _build_forced_tool_selection("scroll_screen", {"direction": "up", "amount": amount})
    if _SCROLL_LEFT_RE.search(msg):
        print("[Route] deterministic → scroll_screen(left, 10)", flush=True)
        return _build_forced_tool_selection("scroll_screen", {"direction": "left", "amount": 10})
    if _SCROLL_RIGHT_RE.search(msg):
        print("[Route] deterministic → scroll_screen(right, 10)", flush=True)
        return _build_forced_tool_selection("scroll_screen", {"direction": "right", "amount": 10})

    # Dark mode ON
    if _DARK_MODE_ON_RE.search(msg):
        print("[Route] deterministic → set_dark_mode(enabled=True)", flush=True)
        return _build_forced_tool_selection("set_dark_mode", {"enabled": True})

    # Dark mode OFF (includes "switch to light mode")
    if _DARK_MODE_OFF_RE.search(msg):
        print("[Route] deterministic → set_dark_mode(enabled=False)", flush=True)
        return _build_forced_tool_selection("set_dark_mode", {"enabled": False})

    # DND ON
    if _DND_ON_RE.search(msg):
        print("[Route] deterministic → set_do_not_disturb(enabled=True)", flush=True)
        return _build_forced_tool_selection("set_do_not_disturb", {"enabled": True})

    # DND OFF
    if _DND_OFF_RE.search(msg):
        print("[Route] deterministic → set_do_not_disturb(enabled=False)", flush=True)
        return _build_forced_tool_selection("set_do_not_disturb", {"enabled": False})

    # YouTube search
    for pattern in (_YT_SEARCH_FOR_RE, _YT_FIND_ON_RE, _YT_PLAY_ON_RE, _YT_GO_AND_SEARCH_RE):
        m = pattern.search(msg)
        if m:
            query = m.group(1).strip().rstrip(".!?")
            if query:
                print(f'[Route] deterministic → search_youtube(query="{query}")', flush=True)
                return _build_forced_tool_selection("search_youtube", {"query": query})

    # Generic multi-step screen workflow fallback — only after stronger direct routes had a chance
    if _should_route_to_screen_task(msg):
        print(f'[Route] deterministic → execute_screen_task(goal="{msg[:60]}")', flush=True)
        return _build_forced_tool_selection("execute_screen_task", {"goal": msg})

    # Close tab
    if _CLOSE_TAB_RE.search(msg):
        print("[Route] deterministic → close_tab()", flush=True)
        return _build_forced_tool_selection("close_tab", {})

    # Lights — skip if the message is about display mode ("light mode")
    if "mode" not in msg_lower and "theme" not in msg_lower:
        if _LIGHT_OFF_RE.search(msg):
            print("[Route] deterministic → set_light(preset=off)", flush=True)
            return _build_forced_tool_selection("set_light", {"preset": "off"})
        if _LIGHT_ON_RE.search(msg):
            print("[Route] deterministic → set_light(preset=on)", flush=True)
            return _build_forced_tool_selection("set_light", {"preset": "on"})
        if _LIGHT_DIM_RE.search(msg):
            print("[Route] deterministic → set_light(preset=dim)", flush=True)
            return _build_forced_tool_selection("set_light", {"preset": "dim"})
        if _LIGHT_BRIGHT_RE.search(msg):
            print("[Route] deterministic → set_light(preset=bright)", flush=True)
            return _build_forced_tool_selection("set_light", {"preset": "bright"})

    # Volume — explicit level
    m = _VOLUME_LEVEL_RE.search(msg)
    if m:
        level = max(0, min(100, int(m.group(1))))
        print(f"[Route] deterministic → set_volume(level={level})", flush=True)
        return _build_forced_tool_selection("set_volume", {"level": level})

    # Volume — mute/unmute
    if _VOLUME_UNMUTE_RE.search(msg):
        print("[Route] deterministic → set_volume(mute=False)", flush=True)
        return _build_forced_tool_selection("set_volume", {"mute": False})
    if _VOLUME_MUTE_RE.search(msg):
        print("[Route] deterministic → set_volume(mute=True)", flush=True)
        return _build_forced_tool_selection("set_volume", {"mute": True})

    # Volume — relative up/down
    if _VOLUME_UP_RE.search(msg):
        print("[Route] deterministic → set_volume(delta=+15)", flush=True)
        return _build_forced_tool_selection("set_volume", {"delta": 15})
    if _VOLUME_DOWN_RE.search(msg):
        print("[Route] deterministic → set_volume(delta=-15)", flush=True)
        return _build_forced_tool_selection("set_volume", {"delta": -15})

    # Media control — stop/pause/play/skip
    if _MEDIA_STOP_RE.search(msg):
        print("[Route] deterministic → control_media(action=stop)", flush=True)
        return _build_forced_tool_selection("control_media", {"action": "stop"})
    if _MEDIA_PLAY_RE.search(msg):
        print("[Route] deterministic → control_media(action=play)", flush=True)
        return _build_forced_tool_selection("control_media", {"action": "play"})
    if _MEDIA_NEXT_RE.search(msg):
        print("[Route] deterministic → control_media(action=next)", flush=True)
        return _build_forced_tool_selection("control_media", {"action": "next"})

    # Timer — cancel (forced)
    if _TIMER_CANCEL_RE.search(msg):
        print("[Route] deterministic → cancel_timer()", flush=True)
        return _build_forced_tool_selection("cancel_timer", {})

    # Timer — check (forced)
    if _TIMER_CHECK_RE.search(msg):
        print("[Route] deterministic → get_timers()", flush=True)
        return _build_forced_tool_selection("get_timers", {})

    # Timer — set (let LLM extract duration, but inject mac_system domain)
    if _TIMER_SET_RE.search(msg):
        print("[Route] timer intent detected — injecting mac_system", flush=True)
        return None  # fall through to LLM with mac_system injected

    # Summarize conversation with [Name]
    m = _SUMMARIZE_CONVO_RE.search(msg)
    if m:
        contact = m.group(1).strip()
        print(f'[Route] deterministic → summarize_messages(contact="{contact}")', flush=True)
        return _build_forced_tool_selection("summarize_messages", {"contact": contact})

    return None


def _router_mode():
    return (os.getenv("IRIS_ROUTER_MODE") or "structured").strip().lower()


def _use_legacy_router():
    return _router_mode() == "legacy"


def _stringify_tool_value(value) -> str:
    """Convert any tool result payload to a plain string."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    try:
        return json.dumps(value)
    except Exception:
        return str(value)


def _compose_direct_tool_response(tool_result):
    payload = tool_result.get("result") if tool_result.get("ok") else tool_result.get("error")
    if isinstance(payload, dict) and payload.get("summary"):
        return _humanize_tool_error(payload.get("summary"))
    text = _stringify_tool_value(payload)
    if text:
        return _humanize_tool_error(text)
    if tool_result.get("ok"):
        tool_name = (tool_result.get("tool") or "action").replace("_", " ")
        return f"Finished {tool_name}."
    return "I couldn't complete that."


def _humanize_tool_error(result: str) -> str:
    text = _stringify_tool_value(result)
    if not text:
        return text
    if "Accessibility permission" in text:
        return "I need Accessibility permission to control the screen. Go to System Settings → Privacy & Security → Accessibility and add Terminal or Iris."
    if text.startswith(("Click failed:", "Couldn't click", "Drag failed:", "Key press failed:", "Type failed:")):
        return "I had trouble with that screen action — the element may have moved or the page wasn't ready."
    if text.startswith("Couldn't find") and "on screen" in text:
        return "I couldn't spot that on screen. Can you describe it differently?"
    if "No credentials found" in text:
        return "I don't have credentials for that service in Keychain. You can add them in the Keychain Access app."
    return text


def _humanize_tool_result(tool_result):
    result = dict(tool_result)
    payload_key = "result" if result.get("ok") else "error"
    payload = result.get(payload_key)
    if isinstance(payload, str):
        result[payload_key] = _humanize_tool_error(payload)
    result["content"] = json.dumps(
        {
            "ok": result.get("ok"),
            "tool": result.get("tool"),
            "arguments": result.get("arguments"),
            "result": result.get("result"),
            "error": result.get("error"),
        }
    )
    return result


_TOOL_HISTORY_REDACTED_ARGUMENTS = {
    ("type_text", "text"),
    ("chrome_fill_input", "text"),
    ("chrome_fill_by_placeholder", "text"),
    ("set_text_field_by_name", "value"),
    ("complete_2fa", "code"),
}
_TOOL_HISTORY_REDACTED_TOOLS = {"get_credential"}


def _truncate_history_text(text, limit=220):
    text = re.sub(r"\s+", " ", (text or "").strip())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _sanitize_tool_history_value(tool_name, key, value):
    if (tool_name, key) in _TOOL_HISTORY_REDACTED_ARGUMENTS or tool_name in _TOOL_HISTORY_REDACTED_TOOLS:
        return "[redacted]"
    if value is None:
        return None
    return _truncate_history_text(_stringify_tool_value(value), limit=160)


def _sanitize_tool_history_arguments(tool_name, arguments):
    return {
        key: _sanitize_tool_history_value(tool_name, key, value)
        for key, value in (arguments or {}).items()
    }


def finalize_chat(user_message, full_response, tool_calls=None, tool_results=None):
    try:
        tool_names = [tc.get("function", {}).get("name") for tc in (tool_calls or []) if isinstance(tc, dict)]
        record_conversation(user_message, full_response, tool_names)
        if full_response and len(full_response.split()) >= 4:
            save_memory(user_message, full_response)
            print("[Memory] History saved", flush=True)
        else:
            print("[Memory] Skipped — not worth saving", flush=True)
        cleanup_old_memories()
    except Exception as exc:
        logger.debug("finalize_chat error: %s", exc)


def build_messages(user_message, context, extra_messages=None):
    messages = []
    system_parts = [IRIS_PERSONALITY]
    if context:
        system_parts.append(context)
    messages.append({"role": "system", "content": "\n\n".join(p for p in system_parts if p)})
    messages.extend(conversation_history[-30:])
    if extra_messages:
        messages.extend(extra_messages)
    messages.append({"role": "user", "content": user_message})
    return messages


def _build_tool_history_messages(tool_calls, tool_results):
    if not tool_calls or not tool_results:
        return []

    history_calls = []
    history_tools = []

    for index, tool_call in enumerate(tool_calls):
        function = tool_call.get("function") or {}
        tool_name = function.get("name") or "tool"
        tool_call_id = tool_call.get("id") or f"history_{index}_{tool_name}"
        try:
            raw_arguments = json.loads(function.get("arguments") or "{}")
        except Exception:
            raw_arguments = {}
        history_calls.append(
            {
                "id": tool_call_id,
                "type": "function",
                "function": {
                    "name": tool_name,
                    "arguments": json.dumps(
                        _sanitize_tool_history_arguments(tool_name, raw_arguments),
                        ensure_ascii=False,
                    ),
                },
            }
        )

    for index, tool_result in enumerate(tool_results):
        tool_name = tool_result.get("tool") or "tool"
        ok = bool(tool_result.get("ok"))
        payload = tool_result.get("result") if ok else tool_result.get("error")
        if isinstance(payload, dict):
            payload = payload.get("summary") or payload.get("issue_description") or _stringify_tool_value(payload)
        elif isinstance(payload, str):
            payload = _humanize_tool_error(payload)
        else:
            payload = _stringify_tool_value(payload)
        payload = _truncate_history_text(payload, limit=240) if payload else ""
        tool_call_id = tool_result.get("tool_call_id")
        if not tool_call_id and index < len(history_calls):
            tool_call_id = history_calls[index]["id"]
        history_tools.append(
            {
                "role": "tool",
                "tool_call_id": tool_call_id or f"history_{index}_{tool_name}",
                "content": json.dumps(
                    {
                        "ok": ok,
                        "tool": tool_name,
                        "arguments": _sanitize_tool_history_arguments(tool_name, tool_result.get("arguments") or {}),
                        "result": payload if ok else None,
                        "error": None if ok else payload,
                    },
                    ensure_ascii=False,
                ),
            }
        )

    return [{"role": "assistant", "content": "", "tool_calls": history_calls}, *history_tools]


def execute_tool_calls(tool_calls):
    return [_humanize_tool_result(r) for r in _dispatch_execute_tool_calls(tool_calls)]


def _should_skip_final_llm(tool_calls, tool_results):
    if len(tool_calls) != 1 or len(tool_results) != 1:
        return False
    tool_name = tool_results[0].get("tool")
    if get_tool_response_mode(tool_name) != "direct":
        return False
    payload = tool_results[0].get("result") if tool_results[0].get("ok") else tool_results[0].get("error")
    if isinstance(payload, dict) and payload.get("summary"):
        return True
    return payload is None or isinstance(payload, (str, int, float, bool))


def _compose_user_prompt(user_message, context):
    context = (context or "").strip()
    if not context:
        return user_message
    return f"{context}\n\nUSER REQUEST: {user_message}"


_FUNC_CALL_RE = re.compile(
    r'<function[^>]*>.*?</function>'
    r'|'
    r'\{[\s\S]*?"function"[\s\S]*?\}'
    r'|```[\s\S]*?```'
    r'|\[TOOL_CALL\][\s\S]*?\[/TOOL_CALL\]',
    re.DOTALL | re.IGNORECASE,
)

_JUNK_PATTERNS = [
    re.compile(r'<function[^>]*>.*?</function>', re.DOTALL | re.I),
    re.compile(r'\{[\s\S]*?"function"[\s\S]*?\}', re.DOTALL | re.I),
    re.compile(r'\[TOOL_CALL\].*?\[/TOOL_CALL\]', re.DOTALL | re.I),
    re.compile(r'```[\s\S]*?```'),
    re.compile(r'\{"[^}]{0,200}"\s*:', re.DOTALL),
]


def _sanitize_for_speech(text: str) -> str:
    """Strip any raw tool-call markup or JSON blobs before speaking."""
    cleaned = _FUNC_CALL_RE.sub("", text).strip()
    if not cleaned or len(cleaned) < 3:
        return ""
    return cleaned


def _clean_response_for_speech(text: str) -> str:
    for pattern in _JUNK_PATTERNS:
        text = pattern.sub("", text)
    text = re.sub(r'\s{2,}', ' ', text).strip()
    return text


def _recent_computer_interaction() -> bool:
    for msg in reversed(conversation_history[-8:]):
        if msg.get("role") != "assistant":
            continue
        for tool_call in (msg.get("tool_calls") or []):
            function = tool_call.get("function") or {}
            if function.get("name") in _RECENT_COMPUTER_CONTROL_TOOLS:
                return True
    return False


def _should_bias_mac_system(user_message: str) -> bool:
    if not _REFERENTIAL_CONTROL_RE.search(user_message.strip()):
        return False
    return last_used_computer_control_tool(max_age_seconds=60.0) or _recent_computer_interaction()


def _should_route_to_screen_task(user_message: str) -> bool:
    msg = user_message.strip().lower()
    if not _CONJUNCTION_RE.search(msg):
        return False
    if " and read " in msg or " and check " in msg:
        return False
    return bool(_SCREEN_TASK_MULTI_RE.search(msg))


def _collect_write_validation_errors(tool_calls):
    errors = {}
    for tool_call in (tool_calls or []):
        function = tool_call.get("function") or {}
        tool_name = function.get("name") or ""
        if tool_name not in _WRITE_TOOLS:
            continue
        try:
            arguments = json.loads(function.get("arguments") or "{}")
        except Exception:
            errors[tool_name] = "invalid JSON arguments"
            continue
        parameters = ((_TOOL_DEF_BY_NAME.get(tool_name) or {}).get("function") or {}).get("parameters") or {}
        required = parameters.get("required") or []
        missing = [key for key in required if arguments.get(key) in (None, "", [])]
        if missing:
            errors[tool_name] = f"missing required fields: {', '.join(missing)}"
    return errors


def _repair_write_args(user_message, context, selection, write_validation_errors):
    return None


def _retry_failed_writes(user_message, context, selection, tool_calls, failed_write_results):
    return None


def _trim_messages_for_tool_selection(messages, max_history=6):
    """
    Trim conversation history in messages for tool-selection LLM calls.
    Tool routing only needs recent context — keeps system prompts and the current user
    message but limits history to max_history entries to stay within Groq TPM limits.
    """
    system_msgs = [m for m in messages if m.get("role") == "system"]
    non_system = [m for m in messages if m.get("role") != "system"]
    if not non_system:
        return messages
    current_user = non_system[-1:]
    history = non_system[:-1]
    return system_msgs + history[-max_history:] + current_user


_SCREEN_TASK_MULTI_RE = re.compile(
    r'\b(?:open|go\s+to|navigate\s+to)\b.+\b(?:and|then)\b.+\b(?:click|press|tap|type|fill|enter|submit|search|find|scroll|drag|select|show|browse|inspect|explore|look\s+for|look\s+up)\b',
    re.I,
)


_DOMAIN_IN_MSG_RE = re.compile(
    r'\b(?:go\s+to|open|navigate\s+to|visit|take\s+me\s+to)\s+'
    r'((?:https?://)?(?:[\w-]+\.)+(?:com|org|net|io|edu|gov|co|app|dev|ai|msu)(?:/\S*)?)',
    re.I,
)
# Matches: "save my login for d2l", "save my d2l login", "store my github password"
_SAVE_LOGIN_RE_A = re.compile(
    r'\b(?:save|store|remember)\s+(?:my\s+)?(?:login|password|credentials?|username)\s+'
    r'(?:for\s+)?(?P<site>[\w.-]+)',
    re.I,
)
_SAVE_LOGIN_RE_B = re.compile(
    r'\b(?:save|store|remember)\s+(?:my\s+)?(?P<site>[\w.-]+)\s+'
    r'(?:login|password|credentials?|username)',
    re.I,
)
_LIST_LOGINS_RE = re.compile(
    r'\b(?:what\s+logins?|list\s+(?:my\s+)?(?:logins?|passwords?|credentials?)|'
    r'(?:what|which)\s+(?:sites?|accounts?)\s+(?:do\s+you\s+have|have\s+you\s+saved))',
    re.I,
)


def _save_credential_flow(site: str):
    """Generator: prompts user for username then password, saves to vault."""
    from ears import listen_for_command
    from autonomy.auto_login import save_credential_interactive

    yield f"What's your username or email for {site}?"
    username = listen_for_command(max_wait=15)
    if not username:
        yield "I didn't catch that. Try again by saying save my login for " + site + "."
        return

    yield f"Got it. Now say your password for {site}."
    password = listen_for_command(max_wait=15)
    if not password:
        yield "I didn't catch the password. Try again."
        return

    ok = save_credential_interactive(site, username.strip(), password.strip())
    if ok:
        yield f"Done, I've saved your {site} login securely in Keychain."
    else:
        yield f"Something went wrong saving that. Check that Keychain is accessible."


def _handle_credential_command(user_message: str):
    """Handle save/list credential voice commands. Returns response string or None."""
    list_match = _LIST_LOGINS_RE.search(user_message)
    if list_match:
        from autonomy.credential_vault import list_sites
        sites = list_sites()
        if not sites:
            return "I don't have any saved logins yet."
        return "I have saved logins for: " + ", ".join(sites) + "."

    save_match = _SAVE_LOGIN_RE_A.search(user_message) or _SAVE_LOGIN_RE_B.search(user_message)
    if save_match:
        site = save_match.group("site").strip()
        return f"__SAVE_CREDENTIAL__{site}"

    return None


def _build_tool_selection_messages(user_message, classifier_context=""):
    messages = [
        {"role": "system", "content": IRIS_PERSONALITY},
        {"role": "system", "content": TOOL_INSTRUCTIONS},
    ]
    messages.extend(conversation_history[-6:])
    messages.append({"role": "user", "content": _compose_user_prompt(user_message, classifier_context)})
    return messages

def _select_tool_call(user_message, base_messages, classifier_context=""):
    autonomous_task_request = _should_start_autonomous_task(user_message)

    # Autonomy check runs BEFORE deterministic routes so that multi-step "go to X and do Y"
    # requests reach start_autonomous_task instead of being intercepted by single-action patterns.
    # extract_requested_website_url returns None for messages with connectors like "and/then",
    website_url = extract_requested_website_url(user_message)
    has_domain = bool(website_url or _DOMAIN_IN_MSG_RE.search(user_message))
    if autonomous_task_request and has_domain:
        # Let specialized single-action patterns win first (YouTube search, etc.)
        if not any(p.search(user_message) for p in (_YT_SEARCH_FOR_RE, _YT_FIND_ON_RE, _YT_PLAY_ON_RE, _YT_GO_AND_SEARCH_RE)):
            print(f'[Route] autonomy → start_autonomous_task(goal="{user_message[:60]}")', flush=True)
            return _build_forced_tool_selection("start_autonomous_task", {"goal": user_message})

    forced = _deterministic_route(user_message)
    if forced:
        return forced

    if website_url:
        return _build_forced_tool_selection("open_url", {"url": website_url})

    mac_bias = _should_bias_mac_system(user_message)
    hint_parts = []
    if classifier_context:
        hint_parts.append(classifier_context)
    if mac_bias:
        hint_parts.append(
            "The user is likely referring to the current screen or the immediately previous computer action. Prefer computer, browser, or system control tools when relevant."
        )
        print("[Route] recent computer context → biasing tool selection", flush=True)
    if autonomous_task_request:
        hint_parts.append(
            "This request looks like a multi-step autonomous task. If opening a website or web app is only the first step and Iris must continue finding, searching, clicking, filling, or logging in, prefer start_autonomous_task. Use open_url only for simple one-step navigation."
        )
        print("[Route] autonomy hint → biasing tool selection", flush=True)

    # Trim history to stay within Groq 12k TPM limit for tool-selection calls
    selection_messages = _build_tool_selection_messages(user_message, classifier_context=classifier_context)
    if hint_parts:
        selection_messages = [{"role": "system", "content": "\n\n".join(part for part in hint_parts if part)}] + selection_messages

    return call_with_tools(selection_messages, tools=_TOOL_DEFINITIONS)


def _maybe_route_active_task(user_message: str):
    active_task = _task_controller.get_active_task()
    if not active_task:
        return None

    msg_lower = user_message.lower().strip()

    if msg_lower in ("continue", "keep going", "go ahead", "proceed", "resume", "next"):
        from autonomy.task_models import TaskStatus
        if active_task.status == TaskStatus.PAUSED_APPROVAL and active_task.pending_approval:
            response = _task_controller.approve_pending_action(active_task, approved=True)
            return {"kind": "direct", "response": response}
        return {"kind": "direct", "response": "Task will continue..."}

    if msg_lower in ("yes", "approve", "ok", "do it", "go for it"):
        if active_task.pending_approval:
            response = _task_controller.approve_pending_action(active_task, approved=True)
            return {"kind": "direct", "response": response}

    if msg_lower in ("no", "cancel", "stop", "don't", "abort"):
        response = _task_controller.cancel_task()
        return {"kind": "direct", "response": response}

    if any(p in msg_lower for p in ["task status", "what's the task", "where are we", "task progress"]):
        from autonomy.task_context import format_task_status_summary
        response = format_task_status_summary(active_task)
        return {"kind": "direct", "response": response}

    return None


def _should_start_autonomous_task(user_message: str) -> bool:
    msg = user_message.strip().lower()

    if not _CONJUNCTION_RE.search(msg):
        return False

    if " and read " in msg or " and check " in msg:
        return False

    return bool(_SCREEN_TASK_MULTI_RE.search(msg))


def _get_relevant_memories(user_message):
    if not needs_memory(user_message):
        return ""
    result = {"memories": ""}
    def _retrieve():
        result["memories"] = retrieve_memory(user_message)
    worker = threading.Thread(target=_retrieve, daemon=True)
    worker.start()
    worker.join(timeout=2.0)
    return result["memories"]


def _prepare_turn(user_message):
    if any(trigger in user_message.lower() for trigger in RULE_TRIGGERS):
        add_rule(user_message)

    # Check for active task routing first
    task_route = _maybe_route_active_task(user_message)
    if task_route:
        return task_route

    special_result = check_fast_path(user_message)
    if special_result:
        return {
            "kind": "direct",
            "response": special_result,
            "mode": route(user_message),
            "messages": None,
            "tool_calls": [],
            "tool_results": [],
        }

    cred_result = _handle_credential_command(user_message)
    if cred_result:
        return {
            "kind": "direct",
            "response": cred_result,
            "mode": route(user_message),
            "messages": None,
            "tool_calls": [],
            "tool_results": [],
        }

    relevant_memories = _get_relevant_memories(user_message)
    context = build_context(user_message, relevant_memories)
    classifier_context = build_classifier_context()
    mode = route(user_message)
    base_messages = build_messages(user_message, context)
    selection_messages = _build_tool_selection_messages(user_message, classifier_context)


    selection = _select_tool_call(user_message, selection_messages, classifier_context=classifier_context)
    provider = selection.get("provider") or "?"


    tool_calls = selection.get("tool_calls") or []
    if not tool_calls:
        raw_content = selection.get("content") or ""
        response = _DSML_BLOCK_RE.sub("", raw_content).strip()
        if not response:
            if mode == "deep":
                print("[Route] no tool → deepseek-reasoner", flush=True)
                response = call_deepseek(base_messages, model="deepseek-reasoner")
            if not response:
                print(f"[Route] no tool → direct  [{provider}]", flush=True)
                response = call_with_fallback(base_messages)
        else:
            print(f"[Route] no tool → direct  [{provider}]", flush=True)
        return {
            "kind": "direct",
            "response": response or "APIs aren't responding right now. Try again in a second.",
            "mode": mode,
            "messages": base_messages,
            "tool_calls": [],
            "tool_results": [],
        }


    write_validation_errors = _collect_write_validation_errors(tool_calls)
    if write_validation_errors:
        print(f"[Repair] arg validation failed: {list(write_validation_errors.keys())} — attempting repair", flush=True)
        repaired = _repair_write_args(user_message, context, selection, write_validation_errors)
        if repaired and repaired.get("tool_calls"):
            selection = repaired
            tool_calls = repaired.get("tool_calls")
            provider = repaired.get("provider") or provider
            print(f"[Repair] repaired args for {list(write_validation_errors.keys())}", flush=True)
        else:
            print("[Repair] repair returned no tool_calls — proceeding with original", flush=True)


    tool_results = execute_tool_calls(tool_calls)


    failed_write_results = [
        r for r in tool_results
        if not r.get("ok") and r.get("tool") in _WRITE_TOOLS
    ]
    if failed_write_results:
        failed_names = [r.get("tool") for r in failed_write_results]
        print(f"[Repair] write tool failed: {failed_names} — retrying once", flush=True)
        retry_sel = _retry_failed_writes(user_message, context, selection, tool_calls, failed_write_results)
        if retry_sel and retry_sel.get("tool_calls"):
            retry_tool_calls = retry_sel.get("tool_calls") or []
            retry_results = execute_tool_calls(retry_tool_calls)
            still_failing = [
                r for r in retry_results
                if not r.get("ok") and r.get("tool") in _WRITE_TOOLS
            ]
            if not still_failing:
                tool_results = retry_results
                tool_calls = retry_tool_calls
                selection = retry_sel
            else:
                print(f"[Repair] retry still failing for {[r.get('tool') for r in still_failing]} — LLM will surface error", flush=True)
        else:
            print("[Repair] retry returned no tool_calls — LLM will surface original error", flush=True)

    record_tool_turn(user_message, tool_calls, tool_results)

    if _should_skip_final_llm(tool_calls, tool_results):
        print("[Synth] direct (skipped LLM)", flush=True)
        return {
            "kind": "direct",
            "response": _compose_direct_tool_response(tool_results[0]),
            "mode": mode,
            "messages": base_messages,
            "tool_calls": tool_calls,
            "tool_results": tool_results,
        }
    tool_messages = [
        {
            "role": "tool",
            "tool_call_id": result["tool_call_id"],
            "content": result["content"],
        }
        for result in tool_results
    ]


    final_messages = build_messages(
        user_message,
        context,
        extra_messages=[
            {
                "role": "assistant",
                "content": selection.get("content") or "",
                "tool_calls": tool_calls,
            },
            *tool_messages,
        ],
    )
    return {
        "kind": "tool_result",
        "response": None,
        "mode": mode,
        "messages": final_messages,
        "tool_calls": tool_calls,
        "tool_results": tool_results,
    }


def _generate_final_response(messages, mode):
    if mode == "fast":
        print("[Synth] fast → ollama/groq", flush=True)
        return call_with_fast_fallback(messages) or "APIs aren't responding right now. Try again in a second."
    if mode == "deep":
        print("[Synth] deep → claude → deepseek-reasoner", flush=True)
        final_response = call_claude_reasoning(messages)
        if not final_response:
            final_response = call_deepseek(messages, model="deepseek-reasoner")
        if final_response:
            return final_response
    print("[Synth] balanced → ollama/deepseek/groq", flush=True)
    final_response = call_with_fallback(messages)
    return final_response or "APIs aren't responding right now. Try again in a second."


def chat(user_message):
    if _use_legacy_router():
        return legacy_runtime.chat(user_message, conversation_history)
    t_start = time.time()
    logger.info("Iris thinking...")


    fast_response = check_fast_path(user_message)
    if fast_response:
        print("[Route] fast-path cache hit", flush=True)
        conversation_history.append({"role": "user", "content": user_message})
        conversation_history.append({"role": "assistant", "content": fast_response})
        return fast_response


    turn = _prepare_turn(user_message)
    if turn["kind"] == "direct":
        final_response = turn["response"]
    else:
        final_response = _generate_final_response(turn["messages"], turn["mode"])


    final_response = _clean_response_for_speech(final_response)
    logger.info("Timing total: %.2fs", time.time() - t_start)
    finalize_chat(user_message, final_response, turn.get("tool_calls"), turn.get("tool_results"))
    return final_response


def chat_stream(user_message):
    if _use_legacy_router():
        yield from legacy_runtime.chat_stream(user_message, conversation_history)
        return
    t_start = time.time()
    logger.info("Iris thinking...")


    fast_response = check_fast_path(user_message)
    if fast_response:
        print("[Route] fast-path cache hit", flush=True)
        conversation_history.append({"role": "user", "content": user_message})
        conversation_history.append({"role": "assistant", "content": fast_response})
        yield fast_response
        return


    turn = _prepare_turn(user_message)
    if turn["kind"] == "direct":
        response = turn["response"]
        if response.startswith("__SAVE_CREDENTIAL__"):
            site = response[len("__SAVE_CREDENTIAL__"):]
            yield from _save_credential_flow(site)
            return
        final_response = _clean_response_for_speech(response)
        for sentence in _split_sentences(final_response):
            yield sentence
        logger.info("Timing total: %.2fs", time.time() - t_start)
        finalize_chat(user_message, final_response, turn.get("tool_calls"), turn.get("tool_results"))
        return


    print(f"[Synth] streaming  [{turn['mode']} mode]", flush=True)
    collected = []
    for sentence in _stream_with_fallback(turn["messages"], turn["mode"]):
        clean = _sanitize_for_speech(sentence)
        if clean:
            collected.append(clean)
            yield clean


    logger.info("Timing total: %.2fs", time.time() - t_start)
    final_response = " ".join(collected).strip() or "APIs aren't responding right now. Try again in a second."
    finalize_chat(user_message, final_response, turn.get("tool_calls"), turn.get("tool_results"))
