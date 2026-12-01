import json
import os
import re
import shlex

from capabilities.common import parse_llm_json, run_terminal, safe_groq_completion


_SAFE_EXECUTABLES = {
    "python", "python3", "node", "npm", "npx", "yarn", "pnpm",
    "bash", "sh", "zsh", "ruby", "perl", "go", "java", "javac",
    "cargo", "dotnet", "swift", "gcc", "g++", "clang", "clang++",
    "pip", "pip3", "pytest", "make", "cmake",
    "ls", "pwd", "whoami", "echo", "cat",
}

_DANGEROUS_PATTERNS = [
    r"\brm\b",
    r"\brm\s+-rf?\b",
    r"\bsudo\b",
    r"\bmkfs\b",
    r"\bmkfs\.[a-z0-9]+\b",
    r"\bdd\b",
    r"\bdiskutil\b",
    r"\bshutdown\b",
    r"\breboot\b",
    r"\bhalt\b",
    r"\bkillall\b",
    r"\bpkill\b",
    r"\bchown\b",
    r"\bchmod\b",
]

_SHELL_META_CHARS = ["|", ">", "<", "&&", "||", ";", "\n", "`", "$("]


def _is_safe_exec_command(command):
    lowered = command.lower().strip()
    if not lowered:
        return False, "empty command"
    if any(op in command for op in _SHELL_META_CHARS):
        return False, "complex shell operators are not allowed"
    if any(re.search(pat, lowered) for pat in _DANGEROUS_PATTERNS):
        return False, "potentially destructive command"
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False, "invalid shell syntax"
    if not tokens:
        return False, "empty command"
    cmd_name = os.path.basename(tokens[0])
    if cmd_name not in _SAFE_EXECUTABLES:
        return False, f"only safe executables are allowed ({cmd_name} blocked)"
    for token in tokens[1:]:
        if token.startswith("/") and not token.startswith(("/Users/", "/tmp/", "/var/folders/")):
            return False, "paths outside your home directory are blocked"
    return True, ""


def run_script(user_message):
    """Run a script or terminal command by voice."""
    try:
        prompt = f"""Extract the exact terminal command to run from this message.

Message: \"{user_message}\"

Respond with ONLY a JSON object:
{{
    \"command\": \"exact terminal command to run\",
    \"is_runnable\": true or false
}}

Rules:
- is_runnable=true only if user clearly wants to run/execute something
- For \"run main.py\" → python3 ~/Desktop/IrisOS/main.py
- For \"run my script X\" → python3 ~/Desktop/X
- For \"run this\" or \"execute this\" → infer from context, return is_runnable=false if unclear
- Keep paths relative to home directory
- NEVER run dangerous commands (rm -rf /, sudo, format, wipe)
"""
        response = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=100,
        )
        data = parse_llm_json(response.choices[0].message.content)

        if not data.get("is_runnable"):
            return None

        cmd = data.get("command", "")
        if not cmd:
            return None

        ok, reason = _is_safe_exec_command(cmd)
        if not ok:
            return (
                "For safety, I won't run that command automatically. "
                f"({reason}) If you want, run it manually in Terminal."
            )

        print(f"[Iris running: {cmd}]")
        result = run_terminal(cmd)
        if result:
            if len(result) > 500:
                result = result[:500] + "... [truncated]"
            return f"Output: {result}"
        return "Script ran with no output."

    except Exception as e:
        print(f"[Script execution error: {e}]")
        return None


EXECUTION_KEYWORDS = [
    "run ",
    "execute ",
    "run my ",
    "run the ",
    "start the script",
    "compile",
    "python ",
    "node ",
    "bash ",
]


def execution_action(user_message):
    msg = user_message.lower()
    if not any(kw in msg for kw in EXECUTION_KEYWORDS):
        return None
    if any(w in msg for w in ["run spotify", "run music", "run chrome", "run safari"]):
        return None
    return run_script(user_message)
