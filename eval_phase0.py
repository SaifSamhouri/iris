import json
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import tool_runtime


def _fmt_date(days_ahead):
    day = datetime.now().date() + timedelta(days=days_ahead)
    return f"{day.strftime('%B')} {day.day}, {day.year}"


TOMORROW = _fmt_date(1)

TUNING_CASES = [
    {"id": "t01", "prompt": "shoot my mom a text saying I'm on my way", "tool_sets": [["send_message"]], "arg_rules": {"send_message": {"contact": {"contains": "mom"}, "content": {"contains": "on my way"}}}, "direct": True, "write": True},
    {"id": "t02", "prompt": "read my last message from Omar", "tool_sets": [["read_last_message"]], "arg_rules": {"read_last_message": {"contact": {"contains": "omar"}}}, "direct": True},
    {"id": "t03", "prompt": "turn off the lights and remind me to check my email at 9", "tool_sets": [["set_light", "add_reminder"]], "arg_rules": {"set_light": {"preset": "off"}, "add_reminder": {"title": {"contains": "check my email"}, "time": {"contains": "9"}}}, "direct": False, "write": True, "multi": True},
    {"id": "t04", "prompt": "what's the weather like and do I have anything this afternoon", "tool_sets": [["get_weather", "get_calendar"]], "arg_rules": {"get_calendar": {"timeframe": {"one_of": ["today", "upcoming", "range"]}}}, "direct": False, "multi": True},
    {"id": "t05", "prompt": "brief me on today", "tool_sets": [["morning_briefing"]], "arg_rules": {}, "direct": True},
    {"id": "t06", "prompt": "take a screenshot and open my resume", "tool_sets": [["take_screenshot", "open_file"], ["take_screenshot", "find_files", "open_file"]], "arg_rules": {"open_file": {"path": {"contains": "resume"}}, "find_files": {"query": {"contains": "resume"}}}, "direct": False, "multi": True},
    {"id": "t07", "prompt": "find my resume", "tool_sets": [["find_files"]], "arg_rules": {"find_files": {"query": {"contains": "resume"}}}, "direct": False},
    {"id": "t08", "prompt": "how much storage do I have", "tool_sets": [["get_storage"]], "arg_rules": {}, "direct": False},
    {"id": "t09", "prompt": "open YouTube and search for Detroit Lions highlights", "tool_sets": [["search_youtube"], ["open_url", "search_youtube"]], "arg_rules": {"search_youtube": {"query": {"contains_all": ["detroit", "lions", "highlights"]}}, "open_url": {"url": {"contains": "youtube"}}}, "direct": {"one_of": [True, False]}, "multi": True},
    {"id": "t10", "prompt": "add dinner with Omar tomorrow at 7", "tool_sets": [["add_calendar_event"]], "arg_rules": {"add_calendar_event": {"title": {"contains_all": ["dinner", "omar"]}, "date": TOMORROW, "time": {"contains": "7"}}}, "direct": True, "write": True},
    {"id": "t11", "prompt": "delete my dentist appointment", "tool_sets": [["delete_calendar_event"]], "arg_rules": {"delete_calendar_event": {"title": {"contains": "dentist"}}}, "direct": True, "write": True},
    {"id": "t12", "prompt": "what's on my calendar this week", "tool_sets": [["get_calendar"]], "arg_rules": {"get_calendar": {"timeframe": {"one_of": ["upcoming", "range"]}}}, "direct": False},
    {"id": "t13", "prompt": "crank up the volume", "tool_sets": [["set_volume"]], "arg_rules": {"set_volume": {"delta": 15}}, "direct": True},
    {"id": "t14", "prompt": "kill the music", "tool_sets": [["control_media"]], "arg_rules": {"control_media": {"action": {"one_of": ["pause", "play_pause", "stop"]}}}, "direct": True},
    {"id": "t15", "prompt": "turn on dark mode", "tool_sets": [["set_dark_mode"]], "arg_rules": {"set_dark_mode": {"enabled": True}}, "direct": True},
    {"id": "t16", "prompt": "what's the weather in Lansing", "tool_sets": [["get_weather"]], "arg_rules": {"get_weather": {"location": {"contains": "lansing"}}}, "direct": False},
    {"id": "t17", "prompt": "summarize my conversation with Jake", "tool_sets": [["summarize_messages"]], "arg_rules": {"summarize_messages": {"contact": {"contains": "jake"}}}, "direct": False},
    {"id": "t18", "prompt": "what's going on in the group chat", "tool_sets": [["read_group_chat"], []], "arg_rules": {"read_group_chat": {"chat_name": {"present": True}}}, "direct": {"one_of": [True, False]}},
    {"id": "t19", "prompt": "how many lines of code are you", "tool_sets": [[]], "arg_rules": {}, "direct": True},
    {"id": "t20", "prompt": "who are you", "tool_sets": [[]], "arg_rules": {}, "direct": True},
    {"id": "t21", "prompt": "set a reminder to call the dentist tomorrow at 10", "tool_sets": [["add_reminder"]], "arg_rules": {"add_reminder": {"title": {"contains_all": ["call", "dentist"]}, "date": TOMORROW, "time": {"contains": "10"}}}, "direct": True, "write": True},
    {"id": "t22", "prompt": "open Spotify", "tool_sets": [["open_application"]], "arg_rules": {"open_application": {"name": {"contains": "spotify"}}}, "direct": True},
    {"id": "t23", "prompt": "go to github.com", "tool_sets": [["open_url"]], "arg_rules": {"open_url": {"url": {"contains": "github.com"}}}, "direct": True},
    {"id": "t24", "prompt": "open Chrome", "tool_sets": [["open_application"]], "arg_rules": {"open_application": {"name": {"contains": "chrome"}}}, "direct": True},
    {"id": "t25", "prompt": "what's the weather and do I have any meetings today", "tool_sets": [["get_weather", "get_calendar"]], "arg_rules": {"get_calendar": {"timeframe": {"one_of": ["today", "upcoming", "range"]}}}, "direct": False, "multi": True},
]

HOLDOUT_CASES = [
    {"id": "h01", "prompt": "text Jake that I'm running 5 minutes late", "tool_sets": [["send_message"]], "arg_rules": {"send_message": {"contact": {"contains": "jake"}, "content": {"contains_all": ["5", "late"]}}}, "direct": True, "write": True},
    {"id": "h02", "prompt": "what reminders do I have today", "tool_sets": [["get_reminders"]], "arg_rules": {}, "direct": False},
    {"id": "h03", "prompt": "what's my next event", "tool_sets": [["get_calendar"]], "arg_rules": {"get_calendar": {"timeframe": "next_event"}}, "direct": False},
    {"id": "h04", "prompt": "search google for best sushi in detroit", "tool_sets": [["search_google"]], "arg_rules": {"search_google": {"query": {"contains_all": ["best", "sushi", "detroit"]}}}, "direct": True},
    {"id": "h05", "prompt": "close this tab", "tool_sets": [["close_tab"]], "arg_rules": {}, "direct": True},
    {"id": "h06", "prompt": "mute the audio", "tool_sets": [["set_volume"]], "arg_rules": {"set_volume": {"mute": True}}, "direct": True},
    {"id": "h07", "prompt": "what apps are open right now", "tool_sets": [["get_running_apps"]], "arg_rules": {}, "direct": False},
    {"id": "h08", "prompt": "open gmail", "tool_sets": [["open_url"]], "arg_rules": {"open_url": {"url": {"contains": "mail.google.com"}}}, "direct": True},
    {"id": "h09", "prompt": "open Finder", "tool_sets": [["open_application"]], "arg_rules": {"open_application": {"name": {"contains": "finder"}}}, "direct": True},
    {"id": "h10", "prompt": "latest apple stock news", "tool_sets": [["search_web"]], "arg_rules": {"search_web": {"query": {"contains_all": ["apple", "stock"]}}}, "direct": False},
    {"id": "h11", "prompt": "look at my screen and tell me what this says", "tool_sets": [["analyze_screen"]], "arg_rules": {"analyze_screen": {"query": {"present": True}}}, "direct": True},
    {"id": "h12", "prompt": "set volume to 30", "tool_sets": [["set_volume"]], "arg_rules": {"set_volume": {"level": 30}}, "direct": True},
    {"id": "h13", "prompt": "pull up YouTube", "tool_sets": [["open_url"]], "arg_rules": {"open_url": {"url": {"contains": "youtube"}}}, "direct": True},
    {"id": "h14", "prompt": "what's the vibe outside", "tool_sets": [["get_weather"]], "arg_rules": {}, "direct": False},
    {"id": "h15", "prompt": "find recent pdf files in downloads", "tool_sets": [["find_recent_files"], ["find_files"]], "arg_rules": {"find_recent_files": {"extension": {"contains": "pdf"}, "location": {"contains": "download"}}, "find_files": {"query": {"contains": "pdf"}, "location": {"contains": "download"}}}, "direct": False},
]

LIVE_SMOKE_CASES = [
    {"id": "s01", "prompt": "how much storage do I have", "expected_tools": ["get_storage"]},
    {"id": "s02", "prompt": "what apps are open right now", "expected_tools": ["get_running_apps"]},
    {"id": "s03", "prompt": "what's my next event", "expected_tools": ["get_calendar"]},
    {"id": "s04", "prompt": "what's my memory usage", "expected_tools": [["get_memory"], ["get_cpu"]]},
    {"id": "s05", "prompt": "who are you", "expected_tools": [[]]},
]


def _normalize_tool_sets(tool_sets):
    return [tuple(sorted(tool_set)) for tool_set in tool_sets]


@contextmanager
def _isolated_runtime():
    original_history = list(tool_runtime.conversation_history)
    original_get_memories = tool_runtime._get_relevant_memories
    tool_runtime.conversation_history.clear()
    tool_runtime._get_relevant_memories = lambda _: ""
    try:
        yield
    finally:
        tool_runtime.conversation_history.clear()
        tool_runtime.conversation_history.extend(original_history)
        tool_runtime._get_relevant_memories = original_get_memories


def _parse_tool_calls(tool_calls):
    parsed = []
    for index, tool_call in enumerate(tool_calls or []):
        function = tool_call.get("function") or {}
        raw_arguments = function.get("arguments") or "{}"
        try:
            arguments = json.loads(raw_arguments)
        except Exception:
            arguments = {"__raw__": raw_arguments}
        parsed.append({"id": tool_call.get("id") or f"tool_{index}", "name": function.get("name"), "arguments": arguments})
    return parsed


def _stub_results(parsed_tools):
    results = []
    for tool in parsed_tools:
        name = tool["name"]
        mode = tool_runtime.get_tool_response_mode(name)
        payload = f"stub:{name}" if mode == "direct" else {"stub": name}
        content = {"ok": True, "tool": name, "arguments": tool["arguments"], "result": payload, "error": None}
        results.append({"ok": True, "tool": name, "tool_call_id": tool["id"], "arguments": tool["arguments"], "result": payload, "error": None, "content": json.dumps(content)})
    return results


def _matches_rule(actual, rule):
    if isinstance(rule, dict):
        if "contains" in rule:
            return rule["contains"].lower() in str(actual or "").lower()
        if "contains_all" in rule:
            value = str(actual or "").lower()
            return all(part.lower() in value for part in rule["contains_all"])
        if "one_of" in rule:
            return any(_matches_rule(actual, option) for option in rule["one_of"])
        if "present" in rule:
            return bool(actual not in (None, "", [], {})) == bool(rule["present"])
    if isinstance(rule, str):
        return str(actual or "").strip().lower() == rule.strip().lower()
    return actual == rule


def _match_tools(actual_names, tool_sets):
    actual = tuple(sorted(actual_names))
    return actual in _normalize_tool_sets(tool_sets)


def _match_args(parsed_tools, case):
    actual_by_name = {tool["name"]: tool["arguments"] for tool in parsed_tools}
    for tool_name, rules in case.get("arg_rules", {}).items():
        if tool_name not in actual_by_name:
            continue
        arguments = actual_by_name[tool_name]
        for key, rule in rules.items():
            if not _matches_rule(arguments.get(key), rule):
                return False
    return True


def _match_directness(actual_direct, expected_direct):
    if expected_direct is None:
        return True
    return _matches_rule(actual_direct, expected_direct)


def _percent(value, total):
    return round((value / total) * 100, 1) if total else 0.0


def _p95(latencies):
    if not latencies:
        return 0.0
    ordered = sorted(latencies)
    index = max(0, int(len(ordered) * 0.95) - 1)
    return round(ordered[index], 1)


def _run_routing_eval(cases):
    results = []
    with _isolated_runtime():
        for case in cases:
            start = time.perf_counter()
            error = None
            try:
                context = tool_runtime.build_context(case["prompt"], "")
                messages = tool_runtime.build_messages(case["prompt"], context)
                selection = tool_runtime._select_tool_call(case["prompt"], messages)
                parsed_tools = _parse_tool_calls(selection.get("tool_calls") or [])
                tool_names = [tool["name"] for tool in parsed_tools if tool["name"]]
                stub_results = _stub_results(parsed_tools)
                direct = not parsed_tools or tool_runtime._should_skip_final_llm(selection.get("tool_calls") or [], stub_results)
                provider = selection.get("provider") or "unknown"
                fallback_used = provider == "groq"
                tool_match = _match_tools(tool_names, case["tool_sets"])
                arg_match = _match_args(parsed_tools, case) if tool_match else False
                direct_match = _match_directness(direct, case.get("direct"))
                passed = tool_match and arg_match and direct_match
                content_preview = (selection.get("content") or "")[:120]
            except Exception as exc:
                parsed_tools = []
                tool_names = []
                direct = False
                provider = "error"
                fallback_used = False
                tool_match = False
                arg_match = False
                direct_match = False
                passed = False
                content_preview = ""
                error = str(exc)
            latency_ms = round((time.perf_counter() - start) * 1000, 1)
            results.append({
                "id": case["id"],
                "prompt": case["prompt"],
                "expected_tools": case["tool_sets"],
                "actual_tools": tool_names,
                "actual_arguments": {tool["name"]: tool["arguments"] for tool in parsed_tools},
                "provider": provider,
                "fallback_used": fallback_used,
                "direct": direct,
                "tool_match": tool_match,
                "arg_match": arg_match,
                "direct_match": direct_match,
                "passed": passed,
                "write": bool(case.get("write")),
                "multi": bool(case.get("multi")),
                "latency_ms": latency_ms,
                "content_preview": content_preview,
                "error": error,
            })
    return results


def _run_live_smoke(cases):
    results = []
    with _isolated_runtime():
        for case in cases:
            start = time.perf_counter()
            tool_results = []
            error = None
            try:
                context = tool_runtime.build_context(case["prompt"], "")
                messages = tool_runtime.build_messages(case["prompt"], context)
                selection = tool_runtime._select_tool_call(case["prompt"], messages)
                parsed_tools = _parse_tool_calls(selection.get("tool_calls") or [])
                actual_tools = [tool["name"] for tool in parsed_tools if tool["name"]]
                provider = selection.get("provider") or "unknown"
                if not parsed_tools:
                    response = (selection.get("content") or "").strip()
                    response = tool_runtime._DSML_BLOCK_RE.sub("", response).strip()
                    if not response:
                        mode = tool_runtime.route(case["prompt"])
                        response = tool_runtime.call_deepseek(messages, model="deepseek-reasoner") if mode == "deep" else None
                        if not response:
                            response = tool_runtime.call_with_fallback(messages)
                    kind = "direct"
                else:
                    tool_results = tool_runtime.execute_tool_calls(selection.get("tool_calls") or [])
                    if tool_runtime._should_skip_final_llm(selection.get("tool_calls") or [], tool_results):
                        response = tool_runtime._compose_direct_tool_response(tool_results[0])
                        kind = "direct"
                    else:
                        tool_messages = [{"role": "tool", "tool_call_id": result["tool_call_id"], "content": result["content"]} for result in tool_results]
                        final_messages = tool_runtime.build_messages(case["prompt"], context, extra_messages=[{"role": "assistant", "content": selection.get("content") or "", "tool_calls": selection.get("tool_calls") or []}, *tool_messages])
                        response = tool_runtime._generate_final_response(final_messages, tool_runtime.route(case["prompt"]))
                        kind = "tool_result"
                response = (response or "").strip()
                expected_sets = case["expected_tools"] if isinstance(case["expected_tools"][0], list) else [case["expected_tools"]]
                tool_match = _match_tools(actual_tools, expected_sets)
                passed = bool(response) and tool_match and all(result.get("ok") for result in tool_results)
            except Exception as exc:
                actual_tools = []
                provider = "error"
                kind = "error"
                response = ""
                tool_match = False
                passed = False
                error = str(exc)
            latency_ms = round((time.perf_counter() - start) * 1000, 1)
            results.append({
                "id": case["id"],
                "prompt": case["prompt"],
                "expected_tools": case["expected_tools"],
                "actual_tools": actual_tools,
                "provider": provider,
                "kind": kind,
                "passed": passed,
                "latency_ms": latency_ms,
                "response_preview": response[:160],
                "tool_errors": [result.get("error") for result in tool_results if not result.get("ok")],
                "error": error,
            })
    return results


def _summarize(results, holdout=False):
    total = len(results)
    passed = sum(result["passed"] for result in results)
    write_results = [result for result in results if result.get("write")]
    multi_results = [result for result in results if result.get("multi")]
    provider_counts = {}
    for result in results:
        provider_counts[result["provider"]] = provider_counts.get(result["provider"], 0) + 1
    return {
        "total": total,
        "passed": passed,
        "accuracy_pct": _percent(passed, total),
        "tool_match_pct": _percent(sum(result["tool_match"] for result in results), total),
        "arg_match_pct": _percent(sum(result["arg_match"] for result in results), total),
        "direct_match_pct": _percent(sum(result["direct_match"] for result in results), total),
        "fallback_count": sum(result["fallback_used"] for result in results),
        "provider_counts": provider_counts,
        "p95_latency_ms": _p95([result["latency_ms"] for result in results]),
        "write_accuracy_pct": _percent(sum(result["passed"] for result in write_results), len(write_results)),
        "multi_accuracy_pct": _percent(sum(result["passed"] for result in multi_results), len(multi_results)),
        "holdout_gate": "baseline_only" if holdout else None,
    }


def main():
    tuning_results = _run_routing_eval(TUNING_CASES)
    holdout_results = _run_routing_eval(HOLDOUT_CASES)
    smoke_results = _run_live_smoke(LIVE_SMOKE_CASES)

    summary = {
        "tuning": _summarize(tuning_results),
        "holdout": _summarize(holdout_results, holdout=True),
        "live_smoke": {
            "total": len(smoke_results),
            "passed": sum(result["passed"] for result in smoke_results),
            "accuracy_pct": _percent(sum(result["passed"] for result in smoke_results), len(smoke_results)),
            "p95_latency_ms": _p95([result["latency_ms"] for result in smoke_results]),
        },
        "gates": {
            "tuning_overall_pass": _summarize(tuning_results)["accuracy_pct"] >= 95.0,
            "write_pass": _summarize(tuning_results)["write_accuracy_pct"] >= 98.0,
            "multi_pass": _summarize(tuning_results)["multi_accuracy_pct"] >= 90.0,
            "holdout_pass": "baseline_only",
        },
    }

    report = {
        "generated_at": datetime.now().isoformat(),
        "summary": summary,
        "tuning_failures": [result for result in tuning_results if not result["passed"]],
        "holdout_failures": [result for result in holdout_results if not result["passed"]],
        "live_smoke_failures": [result for result in smoke_results if not result["passed"]],
        "tuning_results": tuning_results,
        "holdout_results": holdout_results,
        "live_smoke_results": smoke_results,
    }

    output_path = Path("logs") / "phase0_baseline_latest.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(json.dumps(summary, indent=2))
    print(f"report={output_path}")


if __name__ == "__main__":
    main()
