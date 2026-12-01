import json
import logging
from concurrent.futures import ThreadPoolExecutor

from tool_registry import get_tool_executor

logger = logging.getLogger("iris.tool_dispatcher")


MAX_PARALLEL_TOOL_CALLS = 4


def _normalize_tool_call(tool_call):
    function = tool_call.get("function") or {}
    return {
        "id": tool_call.get("id") or function.get("name") or "tool_call",
        "name": function.get("name"),
        "arguments": function.get("arguments") or "{}",
    }


def _parse_arguments(raw_arguments):
    if raw_arguments in (None, ""):
        return {}
    if isinstance(raw_arguments, dict):
        return raw_arguments
    if isinstance(raw_arguments, str):
        try:
            return json.loads(raw_arguments)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON arguments: {exc}") from exc
    raise ValueError("Unsupported tool argument payload.")


def execute_tool_call(tool_call):
    normalized = _normalize_tool_call(tool_call)
    name = normalized["name"]
    tool_id = normalized["id"]
    executor = get_tool_executor(name)

    if not name or executor is None:
        result = {
            "ok": False,
            "tool": name or "unknown",
            "tool_call_id": tool_id,
            "arguments": {},
            "result": None,
            "error": f"Unknown tool: {name}",
        }
        result["content"] = json.dumps(result)
        return result

    try:
        arguments = _parse_arguments(normalized["arguments"])
    except Exception as exc:
        result = {
            "ok": False,
            "tool": name,
            "tool_call_id": tool_id,
            "arguments": {},
            "result": None,
            "error": str(exc),
        }
        result["content"] = json.dumps(result)
        return result

    try:
        output = executor(**arguments)
        result = {
            "ok": True,
            "tool": name,
            "tool_call_id": tool_id,
            "arguments": arguments,
            "result": output,
            "error": None,
        }
    except Exception as exc:
        logger.exception("Tool execution failed: %s", name)
        result = {
            "ok": False,
            "tool": name,
            "tool_call_id": tool_id,
            "arguments": arguments,
            "result": None,
            "error": str(exc),
        }

    result["content"] = json.dumps(
        {
            "ok": result["ok"],
            "tool": result["tool"],
            "arguments": result["arguments"],
            "result": result["result"],
            "error": result["error"],
        }
    )
    return result


def execute_tool_calls(tool_calls):
    raw_calls = list(tool_calls or [])
    if not raw_calls:
        return []

    max_workers = min(MAX_PARALLEL_TOOL_CALLS, len(raw_calls))
    ordered_results = [None] * len(raw_calls)

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(execute_tool_call, tool_call): index
            for index, tool_call in enumerate(raw_calls)
        }
        for future, index in list(future_map.items()):
            ordered_results[index] = future.result()

    return ordered_results
