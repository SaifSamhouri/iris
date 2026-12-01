"""
Multi-step autonomous execution engine.
Breaks a high-level goal into steps, executes them in sequence,
handles errors with checkpoints, and reports what was done.
"""

import json
import os
import requests
from dotenv import load_dotenv

from capabilities.common import safe_groq_completion
from privacy_utils import redact_text

load_dotenv()
_deepseek_key = os.getenv("DEEPSEEK_API_KEY")

# ─────────────────────────────────────────
# TOOL REGISTRY
# Maps action names → (function, description)
# ─────────────────────────────────────────

def _build_registry():
    from mac_control import mac_action
    from calendar_control import calendar_action
    from integrations import reminders_action, notes_action, contacts_action
    from homekit_control import homekit_action
    from system_control import (imessage_action, system_action, browser_action,
                                 screen_action, pomodoro_action, email_action,
                                 file_search_action, dnd_action)
    from search import search
    from briefing import generate_briefing

    registry = {
        "mac":        (mac_action,        "Control Mac: open apps, files, system settings, create files/folders"),
        "calendar":   (calendar_action,   "Read or add calendar events"),
        "reminders":  (reminders_action,  "Set or list reminders"),
        "notes":      (notes_action,      "Create, read, or append to notes"),
        "contacts":   (contacts_action,   "Look up contact info"),
        "lights":     (homekit_action,    "Control bedroom light: on/off/dim/color"),
        "message":    (imessage_action,   "Send or read iMessages"),
        "system":     (system_action,     "Get system info: storage, RAM, CPU, uptime"),
        "browser":    (browser_action,    "Open URLs, search Google/YouTube, control tabs"),
        "screen":     (screen_action,     "Read or describe what's on screen"),
        "pomodoro":   (pomodoro_action,   "Start or cancel a focus timer"),
        "email":      (email_action,      "Check, read, or open email"),
        "files":      (file_search_action,"Find files on the Mac"),
        "dnd":        (dnd_action,        "Enable or disable Do Not Disturb / focus mode"),
        "search":     (lambda q: search(q, user_message=q), "Search the web for real-time info"),
    }

    # Add OAuth integrations if available
    try:
        from google_integration import google_action
        registry["gmail"] = (google_action, "Gmail: read/send/search emails, Google Drive")
    except Exception:
        pass

    try:
        from microsoft_integration import microsoft_action
        registry["outlook"] = (microsoft_action, "Outlook: read/send emails, OneDrive")
    except Exception:
        pass

    try:
        from discord_integration import discord_action
        registry["discord"] = (discord_action, "Discord: send/read messages")
    except Exception:
        pass

    try:
        from linkedin_integration import linkedin_action
        registry["linkedin"] = (linkedin_action, "LinkedIn: profile, posts, connections")
    except Exception:
        pass

    try:
        from accessibility import accessibility_action
        registry["ui"] = (accessibility_action, "Click buttons, fill fields in any macOS app or Chrome")
    except Exception:
        pass

    return registry

# ─────────────────────────────────────────
# PLANNER
# ─────────────────────────────────────────

def _plan_steps(goal, registry):
    """Use DeepSeek to break a goal into ordered steps."""
    tool_list = "\n".join([f"- {name}: {desc}" for name, (_, desc) in registry.items()])

    safe_goal, _ = redact_text(goal)
    prompt = f"""You are Iris, an AI controlling a Mac for Saif. Break this goal into ordered steps using only the available tools.

Goal: "{safe_goal}"

Available tools:
{tool_list}

Respond with ONLY a JSON array of steps. Each step:
{{
    "tool": "tool name from the list above",
    "instruction": "exact natural language instruction to pass to the tool",
    "description": "one-line description of what this step does",
    "required": true or false
}}

Rules:
- required=true means if this step fails, abort the whole plan
- required=false means skip and continue if it fails
- Keep it to 2-6 steps maximum
- Only use tools from the list above
- Make instructions specific and actionable
- If the goal can't be broken into tool steps, return []
"""

    try:
        response = requests.post(
            "https://api.deepseek.com/chat/completions",
            headers={"Authorization": f"Bearer {_deepseek_key}",
                     "Content-Type": "application/json"},
            json={"model": "deepseek-chat",
                  "messages": [{"role": "user", "content": prompt}],
                  "max_tokens": 600},
            timeout=20
        )
        content = response.json()["choices"][0]["message"]["content"].strip()
    except Exception:
        # Fallback to Groq
        resp = safe_groq_completion(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=600,
        )
        content = resp.choices[0].message.content.strip()

    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
    content = content.strip().strip("`")

    try:
        steps = json.loads(content)
        return steps if isinstance(steps, list) else []
    except Exception:
        return []

# ─────────────────────────────────────────
# EXECUTOR
# ─────────────────────────────────────────

def _execute_steps(steps, registry):
    """Execute each step, collect results, handle errors."""
    results = []
    completed = []
    failed = []

    for i, step in enumerate(steps):
        tool_name   = step.get("tool", "")
        instruction = step.get("instruction", "")
        description = step.get("description", tool_name)
        required    = step.get("required", True)

        if tool_name not in registry:
            print(f"[Agent] Unknown tool: {tool_name}")
            failed.append(description)
            if required:
                break
            continue

        fn = registry[tool_name][0]
        print(f"[Agent] Step {i+1}: {description}")

        try:
            result = fn(instruction)
            if result:
                completed.append(description)
                results.append((description, result))
                print(f"[Agent] ✓ {description}: {str(result)[:100]}")
            else:
                # Tool returned None — not applicable or skipped
                print(f"[Agent] ⊘ {description}: no result")
                if required:
                    failed.append(description)
                    break
        except Exception as e:
            print(f"[Agent] ✗ {description}: {e}")
            failed.append(description)
            if required:
                break

    return completed, failed, results

# ─────────────────────────────────────────
# REPORTER
# ─────────────────────────────────────────

def _build_report(goal, completed, failed, results):
    """Generate a natural spoken summary of what was done."""
    result_context = "\n".join([f"- {desc}: {r}" for desc, r in results if r and r != "Done."])

    prompt = f"""You are Iris. Report back on what was just done for this goal.

Goal: "{goal}"
Completed steps: {completed}
Failed steps: {failed}
Key results: {result_context if result_context else "all steps executed silently"}

Deliver a short spoken summary — 1-3 sentences. Call him "sir". Be direct. If things failed, say so briefly. Don't list every step — just report the outcome naturally."""

    resp = safe_groq_completion(
        model="llama-3.3-70b-versatile",
        messages=[{"role": "user", "content": prompt}],
        max_tokens=150,
    )
    return resp.choices[0].message.content.strip()

# ─────────────────────────────────────────
# MAIN ENTRY POINT
# ─────────────────────────────────────────

def run_agent(goal):
    """Full agent loop: plan → execute → report."""
    print(f"[Agent] Goal: {goal}")

    registry = _build_registry()
    steps = _plan_steps(goal, registry)

    if not steps:
        return None  # Not a multi-step goal — let normal chat handle it

    print(f"[Agent] Plan: {len(steps)} steps")
    for i, s in enumerate(steps):
        print(f"  {i+1}. {s.get('description', s.get('tool'))}")

    completed, failed, results = _execute_steps(steps, registry)
    report = _build_report(goal, completed, failed, results)
    return report

# ─────────────────────────────────────────
# DETECTION — is this a multi-step goal?
# ─────────────────────────────────────────

AGENT_TRIGGERS = [
    "set me up", "set up my", "get me ready",
    "prepare for", "prepare my",
    "handle", "take care of", "deal with",
    "do everything", "do all",
    "start my", "wind down", "wrap up",
    "clean up my", "organize my",
    "morning routine", "night routine", "end of day",
    "study mode", "work mode", "focus mode setup",
    "get ready for my", "before my meeting",
    "after my meeting", "when i wake up",
]

def is_agent_request(user_message):
    msg = user_message.lower()
    return any(trigger in msg for trigger in AGENT_TRIGGERS)
