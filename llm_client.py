"""LLM client abstraction — Groq and DeepSeek API calls with streaming support."""

import os
import json
import re
import logging
import time
import requests
from dotenv import load_dotenv
from capabilities.common import safe_groq_completion
from privacy_utils import redact_messages

load_dotenv()

logger = logging.getLogger("iris.llm_client")

# ---------------------------------------------------------------------------
# Ollama — local, free, no API key required
# ---------------------------------------------------------------------------
_OLLAMA_BASE = "http://localhost:11434"
_OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2")
_ollama_last_failure: float = 0.0
_OLLAMA_COOLDOWN = 10.0  # retry quickly — local failures are transient

_deepseek_last_failure: float = 0.0
_DEEPSEEK_COOLDOWN = 60.0

deepseek_api_key = os.getenv("DEEPSEEK_API_KEY")

# Sentence-ending pattern: punctuation followed by space then an uppercase letter or digit.
# Requires next word to start with uppercase/digit — prevents splitting on "U.S. against",
# "Dr. Smith" (lowercase after), decimal numbers, ellipsis, etc.
_SENTENCE_END = re.compile(r'(?<=[.!?])["\']?\s+(?=[A-Z0-9])')


def _normalize_tool_call(tool_call):
    if isinstance(tool_call, dict):
        function = tool_call.get("function") or {}
        return {
            "id": tool_call.get("id") or function.get("name") or "tool_call",
            "type": tool_call.get("type") or "function",
            "function": {
                "name": function.get("name"),
                "arguments": function.get("arguments") or "{}",
            },
        }

    function = getattr(tool_call, "function", None)
    return {
        "id": getattr(tool_call, "id", None) or getattr(function, "name", None) or "tool_call",
        "type": getattr(tool_call, "type", None) or "function",
        "function": {
            "name": getattr(function, "name", None),
            "arguments": getattr(function, "arguments", None) or "{}",
        },
    }


def _normalize_response(*, content, tool_calls=None, finish_reason=None, provider=None):
    return {
        "content": content or "",
        "tool_calls": [_normalize_tool_call(tool_call) for tool_call in (tool_calls or [])],
        "finish_reason": finish_reason,
        "provider": provider,
    }


def _deepseek_chat(payload, timeout=8):
    safe_messages, _ = redact_messages(payload.get("messages", []))
    safe_payload = dict(payload)
    safe_payload["messages"] = safe_messages
    response = requests.post(
        "https://api.deepseek.com/chat/completions",
        headers={
            "Authorization": f"Bearer {deepseek_api_key}",
            "Content-Type": "application/json",
        },
        json=safe_payload,
        timeout=timeout,
        stream=safe_payload.get("stream", False),
    )
    response.raise_for_status()
    return response


_DSML_SEP = "\uff5c"  # U+FF5C FULLWIDTH VERTICAL LINE — DeepSeek's DSML delimiter
_DSML_INVOKE_RE = re.compile(
    r"<\uff5cDSML\uff5cinvoke name=\"([^\"]+)\">(.*?)</\uff5cDSML\uff5cinvoke>",
    re.DOTALL,
)
_DSML_PARAM_RE = re.compile(
    r"<\uff5cDSML\uff5cparameter name=\"([^\"]+)\"[^>]*>(.*?)</\uff5cDSML\uff5cparameter>",
    re.DOTALL,
)
_DSML_BLOCK_RE = re.compile(
    r"<\uff5cDSML\uff5cfunction_calls>.*?</\uff5cDSML\uff5cfunction_calls>",
    re.DOTALL,
)


def _parse_dsml_tool_calls(content):
    """Parse DeepSeek DSML-format tool calls embedded in content.

    Returns (tool_calls_list, cleaned_content). If no DSML found, returns (None, content).
    """
    if f"<{_DSML_SEP}DSML{_DSML_SEP}function_calls>" not in content:
        return None, content

    tool_calls = []
    for i, invoke_match in enumerate(_DSML_INVOKE_RE.finditer(content)):
        tool_name = invoke_match.group(1)
        invoke_body = invoke_match.group(2)
        args = {
            m.group(1): m.group(2).strip()
            for m in _DSML_PARAM_RE.finditer(invoke_body)
        }
        tool_calls.append({
            "id": f"dsml_{i}_{tool_name}",
            "type": "function",
            "function": {"name": tool_name, "arguments": json.dumps(args)},
        })

    clean_content = _DSML_BLOCK_RE.sub("", content).strip()
    return (tool_calls or None), clean_content


def _deepseek_completion(payload, timeout=8):
    response = _deepseek_chat(payload, timeout=timeout)
    data = response.json()
    choices = data.get("choices") or []
    if not choices:
        return None
    choice = choices[0]
    message = choice.get("message") or {}
    content = message.get("content") or ""
    tool_calls = message.get("tool_calls") or []

    # DeepSeek sometimes returns tool calls as DSML markup inside content
    # instead of in the tool_calls field — parse and extract them
    if not tool_calls and content:
        dsml_calls, content = _parse_dsml_tool_calls(content)
        if dsml_calls:
            tool_calls = dsml_calls
            logger.debug("Parsed %d DSML tool call(s) from DeepSeek content", len(tool_calls))

    return _normalize_response(
        content=content,
        tool_calls=tool_calls,
        finish_reason=choice.get("finish_reason"),
        provider="deepseek",
    )


def _groq_completion(payload):
    response = safe_groq_completion(**payload)
    choice = response.choices[0]
    message = choice.message
    return _normalize_response(
        content=getattr(message, "content", None) or "",
        tool_calls=getattr(message, "tool_calls", None) or [],
        finish_reason=getattr(choice, "finish_reason", None),
        provider="groq",
    )


def _ollama_available() -> bool:
    """Return True if Ollama is running locally."""
    global _ollama_last_failure
    if time.time() - _ollama_last_failure < _OLLAMA_COOLDOWN:
        return False
    try:
        r = requests.get(f"{_OLLAMA_BASE}/api/tags", timeout=1)
        return r.status_code == 200
    except Exception:
        return False


def call_ollama(messages, **kwargs) -> str | None:
    """Call local Ollama — OpenAI-compatible endpoint."""
    global _ollama_last_failure
    try:
        payload = {
            "model": _OLLAMA_MODEL,
            "messages": messages,
            "stream": False,
        }
        r = requests.post(
            f"{_OLLAMA_BASE}/v1/chat/completions",
            json=payload,
            timeout=30,
        )
        r.raise_for_status()
        data = r.json()
        return (data["choices"][0]["message"].get("content") or "").strip()
    except Exception as e:
        logger.warning("Ollama error: %s", e)
        _ollama_last_failure = time.time()
        return None


def _stream_ollama(messages):
    """Yield raw token strings from Ollama streaming API."""
    global _ollama_last_failure
    try:
        payload = {
            "model": _OLLAMA_MODEL,
            "messages": messages,
            "stream": True,
        }
        with requests.post(
            f"{_OLLAMA_BASE}/v1/chat/completions",
            json=payload,
            timeout=30,
            stream=True,
        ) as resp:
            resp.raise_for_status()
            for raw_line in resp.iter_lines():
                if not raw_line:
                    continue
                line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
                if not line.startswith("data: "):
                    continue
                data = line[6:]
                if data.strip() == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                    delta = (chunk["choices"][0]["delta"].get("content") or "")
                    if delta:
                        yield delta
                except Exception:
                    continue
    except Exception as e:
        logger.warning("Ollama stream error: %s", e)
        _ollama_last_failure = time.time()


def call_groq(messages, **kwargs):
    """Groq/Llama — fast fallback."""
    try:
        response = safe_groq_completion(
            model="llama-3.3-70b-versatile",
            messages=messages,
            max_tokens=1024,
            **kwargs,
        )
        if kwargs.get("stream"):
            return response
        return response.choices[0].message.content
    except Exception as e:
        logger.warning("Groq error: %s", e)
        return None


def call_deepseek(messages, model="deepseek-chat", **kwargs):
    """DeepSeek — primary model."""
    try:
        normalized = _deepseek_completion(
            {
                "model": model,
                "messages": messages,
                "max_tokens": 1024,
                **kwargs,
            }
        )
        if normalized:
            return normalized["content"]
        return None
    except Exception as e:
        logger.warning("DeepSeek error: %s", e)
        return None


def call_with_fallback(messages, **kwargs):
    """Try Ollama (local/free) first, then DeepSeek, then Groq."""
    global _deepseek_last_failure
    if _ollama_available():
        result = call_ollama(messages)
        if result:
            logger.info("Ollama responded (local)")
            return result
    if time.time() - _deepseek_last_failure < _DEEPSEEK_COOLDOWN:
        logger.info("DeepSeek in cooldown — going straight to Groq")
        return call_groq(messages, **kwargs)
    result = call_deepseek(messages, model="deepseek-chat", **kwargs)
    if result:
        return result
    _deepseek_last_failure = time.time()
    logger.info("DeepSeek unavailable, falling back to Groq")
    return call_groq(messages, **kwargs)


def call_with_fast_fallback(messages):
    """Fast path: Ollama (local/free) → Groq. Skips DeepSeek entirely for speed."""
    if _ollama_available():
        result = call_ollama(messages)
        if result:
            logger.info("Ollama responded (local/fast)")
            return result
    return call_groq(messages)


def call_claude_reasoning(messages) -> str | None:
    """Claude Sonnet for deep reasoning — smarter than DeepSeek-Reasoner."""
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        import anthropic as _anthropic
        client = _anthropic.Anthropic(api_key=api_key)
        system, conversation = _convert_messages_for_anthropic(messages)
        kwargs = {
            "model": "claude-3-5-sonnet-20241022",
            "max_tokens": 2048,
            "messages": conversation,
        }
        if system:
            kwargs["system"] = system
        response = client.messages.create(**kwargs)
        text = "".join(block.text for block in response.content if block.type == "text")
        logger.info("Claude reasoning responded")
        return text.strip() or None
    except Exception as e:
        logger.warning("Claude reasoning error: %s", e)
        return None


def _convert_tools_to_anthropic(tools):
    """Convert OpenAI-format tool definitions to Anthropic format."""
    result = []
    for tool in (tools or []):
        fn = tool.get("function", {})
        result.append({
            "name": fn["name"],
            "description": fn.get("description", ""),
            "input_schema": fn.get("parameters") or {"type": "object", "properties": {}},
        })
    return result


def _convert_messages_for_anthropic(messages):
    """Split OpenAI-style messages into (system_str, conversation_list) for Anthropic."""
    system_parts = []
    conversation = []
    for msg in messages:
        role = msg.get("role", "")
        content = msg.get("content") or ""
        if role == "system":
            if content:
                system_parts.append(content)
        elif role in ("user", "assistant"):
            conversation.append({"role": role, "content": content})
    # Anthropic requires alternating user/assistant — collapse consecutive same-role messages
    merged = []
    for msg in conversation:
        if merged and merged[-1]["role"] == msg["role"]:
            merged[-1]["content"] += "\n" + msg["content"]
        else:
            merged.append(dict(msg))
    # Must start with user
    if not merged or merged[0]["role"] != "user":
        merged.insert(0, {"role": "user", "content": "(start of conversation)"})
    return "\n\n".join(system_parts), merged


def call_with_tools_claude(messages, tools=None, max_tokens=1024):
    """
    Claude Haiku for tool selection — much better natural language understanding than DeepSeek.
    Falls back to None if ANTHROPIC_API_KEY is not set or the call fails.
    """
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    try:
        import anthropic as _anthropic
        client = _anthropic.Anthropic(api_key=api_key)
        system, conversation = _convert_messages_for_anthropic(messages)
        kwargs = {
            "model": "claude-haiku-4-5-20251001",
            "max_tokens": max_tokens,
            "messages": conversation,
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = _convert_tools_to_anthropic(tools)
            kwargs["tool_choice"] = {"type": "auto"}

        response = client.messages.create(**kwargs)

        tool_calls = []
        content_text = ""
        for block in response.content:
            if block.type == "tool_use":
                tool_calls.append({
                    "id": block.id,
                    "type": "function",
                    "function": {
                        "name": block.name,
                        "arguments": json.dumps(block.input),
                    },
                })
            elif block.type == "text":
                content_text += block.text

        return _normalize_response(
            content=content_text,
            tool_calls=tool_calls,
            finish_reason=response.stop_reason,
            provider="claude",
        )
    except Exception as e:
        logger.warning("Claude tool call error: %s — falling back to DeepSeek", e)
        return None


def call_with_tools(messages, tools=None, tool_choice="auto", model="deepseek-chat", max_tokens=1024):
    global _deepseek_last_failure
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = tool_choice

    if time.time() - _deepseek_last_failure >= _DEEPSEEK_COOLDOWN:
        try:
            normalized = _deepseek_completion(payload)
            if normalized is not None:
                return normalized
        except Exception as e:
            logger.warning("DeepSeek tool call error: %s", e)
            _deepseek_last_failure = time.time()
    else:
        logger.info("DeepSeek in cooldown — skipping to Groq for tool call")

    logger.info("DeepSeek tool call unavailable, falling back to Groq")

    groq_payload = {
        "model": "llama-3.3-70b-versatile",
        "messages": messages,
        "max_tokens": max_tokens,
    }
    if tools:
        groq_payload["tools"] = tools
        groq_payload["tool_choice"] = tool_choice

    try:
        return _groq_completion(groq_payload)
    except Exception as e:
        logger.warning("Groq tool call error: %s", e)
        return _normalize_response(
            content="",
            tool_calls=[],
            finish_reason="error",
            provider=None,
        )


def _stream_deepseek(messages, model="deepseek-chat"):
    """Yield raw token strings from DeepSeek streaming API."""
    try:
        resp = _deepseek_chat(
            {"model": model, "messages": messages, "max_tokens": 1024, "stream": True},
            timeout=8,
        )
        for raw_line in resp.iter_lines():
            if not raw_line:
                continue
            line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
            if not line.startswith("data: "):
                continue
            data = line[6:]
            if data.strip() == "[DONE]":
                break
            try:
                chunk = json.loads(data)
                delta = chunk["choices"][0]["delta"].get("content") or ""
                if delta:
                    yield delta
            except Exception:
                continue
    except Exception as e:
        logger.warning("DeepSeek stream error: %s", e)


def _stream_groq(messages):
    """Yield raw token strings from Groq streaming API."""
    try:
        response = safe_groq_completion(
            model="llama-3.3-70b-versatile",
            messages=messages,
            max_tokens=1024,
            stream=True,
        )
        for chunk in response:
            delta = chunk.choices[0].delta.content
            if delta:
                yield delta
    except Exception as e:
        logger.warning("Groq stream error: %s", e)


def _sentences_from_stream(token_iter):
    """Buffer token chunks from a streaming iterator and yield complete sentences.

    DSML tool-call blocks are stripped here rather than at the raw-delta level.
    Because DSML contains no sentence-ending punctuation, the entire block
    accumulates in buf before it would be yielded — making this the reliable
    place to strip it regardless of how the tag was split across stream chunks.
    """
    _dsml_open = f"<{_DSML_SEP}DSML{_DSML_SEP}function_calls>"
    buf = ""
    for token in token_iter:
        buf += token
        # Strip any complete DSML blocks that have fully arrived in the buffer
        if _dsml_open in buf:
            buf = _DSML_BLOCK_RE.sub("", buf).strip()
        # Yield every complete sentence we can find in the buffer
        while True:
            m = _SENTENCE_END.search(buf)
            if not m:
                break
            sentence = buf[:m.start() + 1].strip()  # include the punctuation
            buf = buf[m.end():]
            if sentence:
                yield sentence
    # Yield any trailing text — strip DSML first in case block arrived at end of stream
    remainder = _DSML_BLOCK_RE.sub("", buf).strip()
    if remainder:
        yield remainder


def _stream_with_fallback(messages, mode="balanced"):
    """Stream sentences by mode: fast→Ollama/Groq, deep→Claude/Reasoner, balanced→Ollama/DeepSeek/Groq."""
    global _deepseek_last_failure

    # --- DEEP: smart cloud reasoning (costs usage, worth it) ---
    if mode == "deep":
        result = call_claude_reasoning(messages)
        if not result:
            result = call_deepseek(messages, model="deepseek-reasoner")
        if not result:
            result = call_with_fallback(messages)
        if result:
            for sentence in re.split(r'(?<=[.!?])\s+', result):
                s = sentence.strip()
                if s:
                    yield s
        return

    # --- FAST: Ollama (free) → Groq directly, no DeepSeek ---
    if mode == "fast":
        if _ollama_available():
            got_any = False
            try:
                for sentence in _sentences_from_stream(_stream_ollama(messages)):
                    got_any = True
                    yield sentence
            except Exception:
                pass
            if got_any:
                return
        yield from _sentences_from_stream(_stream_groq(messages))
        return

    # --- BALANCED: Ollama (free) → DeepSeek → Groq ---
    if _ollama_available():
        got_any = False
        try:
            for sentence in _sentences_from_stream(_stream_ollama(messages)):
                got_any = True
                yield sentence
        except Exception:
            pass
        if got_any:
            return

    if time.time() - _deepseek_last_failure < _DEEPSEEK_COOLDOWN:
        logger.info("DeepSeek in cooldown — going straight to Groq")
        yield from _sentences_from_stream(_stream_groq(messages))
        return

    got_any = False
    try:
        for sentence in _sentences_from_stream(_stream_deepseek(messages)):
            got_any = True
            yield sentence
    except Exception:
        pass

    if not got_any:
        _deepseek_last_failure = time.time()
        logger.warning("DeepSeek stream empty — falling back to Groq stream")
        yield from _sentences_from_stream(_stream_groq(messages))
