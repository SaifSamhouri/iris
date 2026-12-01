import json
import os
import subprocess

from capabilities.common import parse_llm_json, safe_groq_completion, run_terminal


_FILE_NOISE = [
    "/node_modules/",
    "/venv/",
    "/site-packages/",
    "/__pycache__/",
    "/.git/",
    "/Library/Caches/",
    "/Library/Logs/",
    "/.Trash/",
    "/dist/",
    "/build/",
    "/coverage/",
    "/PackageCache/",
    "/Library/PackageCache/",
]


def find_files(query, location="~"):
    """Use Spotlight (mdfind) to find files by name, filtering out dependency/cache noise."""
    expanded = os.path.expanduser(location)
    try:
        result = subprocess.run(
            ["mdfind", "-onlyin", expanded, "-name", query],
            capture_output=True,
            text=True,
            timeout=10,
        )
        lines = [
            l
            for l in result.stdout.strip().split("\n")
            if l.strip() and not any(noise in l for noise in _FILE_NOISE)
        ]
        if not lines:
            return f"No files found matching '{query}'."
        top = lines[:10]
        return f"Found {len(top)} file(s):\n" + "\n".join(top)
    except Exception:
        return f"No files found matching '{query}'."


_COMMON_DIRS = {
    "desktop": "~/Desktop",
    "downloads": "~/Downloads",
    "documents": "~/Documents",
    "pictures": "~/Pictures",
    "music": "~/Music",
    "movies": "~/Movies",
    "home": "~",
    "icloud": "~/Library/Mobile Documents/com~apple~CloudDocs",
}

def find_recent_files(extension=None, location="~/Desktop"):
    loc = (location or "~/Desktop").strip()
    # Expand common directory names that arrive without a path prefix
    if loc.lower() in _COMMON_DIRS:
        loc = _COMMON_DIRS[loc.lower()]
    expanded = os.path.expanduser(loc)
    # If still relative (e.g. model passed "Desktop" with capital D), prepend home
    if not os.path.isabs(expanded):
        expanded = os.path.expanduser(f"~/{loc}")
    if extension:
        cmd = f'find "{expanded}" -name "*.{extension}" -maxdepth 3 | head -10'
    else:
        cmd = f'ls -lt "{expanded}" | head -10'
    result = run_terminal(cmd)
    return result if result else "No recent files found."


FILE_SEARCH_KEYWORDS = [
    "find file",
    "find the file",
    "where is",
    "where did i save",
    "where did i put",
    "where'd i put",
    "where'd i save",
    "locate",
    "search for file",
    "find my",
    "look for file",
    "recent files",
    "recently modified",
    "last file i worked on",
    "find all",
    "find a file",
    "pull up",
    "open my",
    "show me my",
]

_OPEN_INTENT_WORDS = ["pull up", "open my", "show me my"]


def file_search_action(user_message):
    msg = user_message.lower()
    if not any(kw in msg for kw in FILE_SEARCH_KEYWORDS):
        return None

    wants_open = any(w in msg for w in _OPEN_INTENT_WORDS)

    try:
        prompt = f"""Extract file search details from this message.

Message: \"{user_message}\"

Respond with ONLY a JSON object:
{{
    \"query\": \"filename or description to search for\",
    \"location\": \"~/Desktop or ~ or ~/Documents etc\",
    \"recent\": true or false
}}

If the user says \"find file X\" query=X. If they say \"find all python files\" query=\"*.py\". Default location is \"~\".
"""
        response = safe_groq_completion(
            model="llama-3.1-8b-instant",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=80,
        )
        data = parse_llm_json(response.choices[0].message.content)

        if data.get("recent"):
            return find_recent_files(location=data.get("location", "~/Desktop"))

        result = find_files(data.get("query", ""), data.get("location", "~"))

        if wants_open and result and "Found" in result:
            lines = result.split("\n")
            if len(lines) > 1:
                first_path = lines[1].strip()
                if os.path.exists(first_path):
                    subprocess.run(["open", first_path], capture_output=True)
                    return f"Opened: {first_path}"

        return result
    except Exception as e:
        print(f"[File search error: {e}]")
        return None
