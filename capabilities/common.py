import os
import re
import json
import time
import subprocess
import logging

from groq import Groq
from dotenv import load_dotenv
from privacy_utils import redact_messages


load_dotenv()

groq_client = Groq(api_key=os.getenv("GROQ_API_KEY"))
logger = logging.getLogger("iris.common")


def run_applescript(script):
    try:
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return result.stdout.strip()
    except Exception as e:
        return f"Error: {e}"


def safe_groq_completion(*, model: str, messages, _max_retries: int = 2, **kwargs):
    redacted_messages, redacted = redact_messages(messages)
    if redacted:
        logger.debug("Sensitive data redacted in Groq request")
    last_exc = None
    for attempt in range(_max_retries + 1):
        try:
            return groq_client.chat.completions.create(
                model=model,
                messages=redacted_messages,
                **kwargs,
            )
        except Exception as exc:
            exc_str = str(exc).lower()
            if "rate limit" in exc_str or "429" in exc_str or "too many requests" in exc_str or "rate_limit" in exc_str:
                wait = 5 * (2 ** attempt)  # 5s, 10s, 20s
                logger.warning(
                    "Groq rate limit — waiting %ds before retry (attempt %d/%d)",
                    wait, attempt + 1, _max_retries + 1,
                )
                time.sleep(wait)
                last_exc = exc
            else:
                raise
    raise last_exc


def run_terminal(command):
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        return result.stdout.strip() or result.stderr.strip()
    except Exception as e:
        return f"Error: {e}"


def parse_llm_json(content):
    """Parse JSON from LLM output.

    Handles:
    - Code-fenced blocks (```json ... ``` or ``` ... ```)
    - Leading/trailing prose outside the JSON object
    - Trailing commas before } or ]
    Raises ValueError with a preview if all strategies fail.
    """
    content = (content or "").strip()

    # Strip code fences
    if "```" in content:
        parts = content.split("```")
        if len(parts) >= 2:
            block = parts[1]
            if block.startswith("json"):
                block = block[4:]
            content = block.strip()
    content = content.strip("`").strip()

    # Fast path: try direct parse first
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass

    # Extract first {...} or [...] block (handles leading prose)
    match = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", content)
    if match:
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError:
            pass

    # Lightweight repair: remove trailing commas before } or ]
    repaired = re.sub(r",\s*([}\]])", r"\1", content)
    try:
        return json.loads(repaired)
    except json.JSONDecodeError:
        pass

    # Repair the extracted block too
    if match:
        repaired_block = re.sub(r",\s*([}\]])", r"\1", match.group(1))
        try:
            return json.loads(repaired_block)
        except json.JSONDecodeError:
            pass

    preview = content[:120].replace("\n", " ")
    raise ValueError(f"parse_llm_json: could not parse JSON — {preview!r}")
