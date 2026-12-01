import json
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import intent_classifier
import legacy_runtime
import tool_runtime


ROOT = Path(__file__).resolve().parent
MATRIX_PATH = ROOT / "eval_phase0_matrix.json"
INITIAL_REPORT_PATH = ROOT / "logs" / "phase0_baseline_latest.json"
OUTPUT_PATH = ROOT / "logs" / "phase0_baseline_expanded_latest.json"


def _fmt_date(days_ahead):
    day = date.today() + timedelta(days=days_ahead)
    return f"{day.strftime('%B')} {day.day}, {day.year}"


_DYNAMIC_VALUES = {
    "$TODAY": _fmt_date(0),
    "$TOMORROW": _fmt_date(1),
    "$DAY_AFTER_TOMORROW": _fmt_date(2),
}


def _resolve_dynamic(value):
    if isinstance(value, str) and value in _DYNAMIC_VALUES:
        return _DYNAMIC_VALUES[value]
    if isinstance(value, list):
        return [_resolve_dynamic(item) for item in value]
    if isinstance(value, dict):
        return {key: _resolve_dynamic(item) for key, item in value.items()}
    return value


def _load_matrix():
    raw = json.loads(MATRIX_PATH.read_text(encoding="utf-8"))
    return _resolve_dynamic(raw)


@contextmanager
def _patched_attributes(target, replacements):
    originals = {name: getattr(target, name) for name in replacements}
    try:
        for name, value in replacements.items():
            setattr(target, name, value)
        yield
    finally:
        for name, value in originals.items():
            setattr(target, name, value)


def _cache_bypass_violation(name):
    def _inner(*args, **kwargs):
        raise RuntimeError(f"Cache path unexpectedly called: {name}")

    return _inner


@contextmanager
def _isolated_structured():
    original_history = list(tool_runtime.conversation_history)
    replacements = {
        "_get_relevant_memories": lambda _: "",
        "check_fast_path": _cache_bypass_violation("tool_runtime.check_fast_path"),
    }
    tool_runtime.conversation_history.clear()
    with _patched_attributes(tool_runtime, replacements):
        try:
            yield
        finally:
            tool_runtime.conversation_history.clear()
            tool_runtime.conversation_history.extend(original_history)


@contextmanager
def _isolated_legacy(prompt, call_log):
    lower_prompt = prompt.lower()

    def _record(name, result=None):
        def _inner(*args, **kwargs):
            call_log.append(name)
            return result

        return _inner

    def _imessage_stub(user_message):
        call_log.append("imessage_action")
        if "group chat" in lower_prompt or "group text" in lower_prompt:
            return "GROUP CHAT STUB"
        return "IMESSAGE_STUB"

    def _search_stub(*args, **kwargs):
        call_log.append("search")
        return "SEARCH STUB"

    replacements = {
        "_get_relevant_memories": lambda _: "",
        "check_fast_path": _cache_bypass_violation("legacy_runtime.check_fast_path"),
        "llm_cache_get": _cache_bypass_violation("legacy_runtime.llm_cache_get"),
        "llm_cache_set": _cache_bypass_violation("legacy_runtime.llm_cache_set"),
        "imessage_action": _imessage_stub,
        "search": _search_stub,
        "mac_action": _record("mac_action", "MAC STUB"),
        "calendar_action": _record("calendar_action", "CALENDAR STUB"),
        "reminders_action": _record("reminders_action", "REMINDER STUB"),
        "notes_action": _record("notes_action", "NOTES STUB"),
        "contacts_action": _record("contacts_action", "CONTACT STUB"),
        "homekit_action": _record("homekit_action", "HOMEKIT STUB"),
        "system_action": _record("system_action", "SYSTEM STUB"),
        "browser_action": _record("browser_action", "BROWSER STUB"),
        "screen_action": _record("screen_action", "SCREEN STUB"),
        "pomodoro_action": _record("pomodoro_action", "POMODORO STUB"),
        "timer_action": _record("timer_action", "TIMER STUB"),
        "email_action": _record("email_action", "EMAIL STUB"),
        "google_action": _record("google_action", "GOOGLE STUB"),
        "microsoft_action": _record("microsoft_action", "MICROSOFT STUB"),
        "discord_action": _record("discord_action", "DISCORD STUB"),
        "linkedin_action": _record("linkedin_action", "LINKEDIN STUB"),
        "accessibility_action": _record("accessibility_action", "UI STUB"),
        "file_search_action": _record("file_search_action", "FILES STUB"),
        "execution_action": _record("execution_action", "EXEC STUB"),
        "git_action": _record("git_action", "GIT STUB"),
        "dnd_action": _record("dnd_action", "DND STUB"),
        "set_speak_rate": _record("set_speak_rate", None),
    }
    with _patched_attributes(legacy_runtime, replacements):
        yield


def _parse_tool_calls(tool_calls):
    parsed = []
    for index, tool_call in enumerate(tool_calls or []):
        function = tool_call.get("function") or {}
        raw_arguments = function.get("arguments") or "{}"
        try:
            arguments = json.loads(raw_arguments)
        except Exception:
            arguments = {"__raw__": raw_arguments}
        parsed.append(
            {
                "id": tool_call.get("id") or f"tool_{index}",
                "name": function.get("name"),
                "arguments": arguments,
            }
        )
    return parsed


def _stub_results(parsed_tools):
    results = []
    for tool in parsed_tools:
        name = tool["name"]
        mode = tool_runtime.get_tool_response_mode(name)
        payload = f"stub:{name}" if mode == "direct" else {"stub": name}
        content = {
            "ok": True,
            "tool": name,
            "arguments": tool["arguments"],
            "result": payload,
            "error": None,
        }
        results.append(
            {
                "ok": True,
                "tool": name,
                "tool_call_id": tool["id"],
                "arguments": tool["arguments"],
                "result": payload,
                "error": None,
                "content": json.dumps(content),
            }
        )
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


def _normalize_sets(expected_sets):
    return [tuple(sorted(item)) for item in expected_sets]


def _match_named_sets(actual_names, expected_sets):
    return tuple(sorted(actual_names)) in _normalize_sets(expected_sets)


def _match_args(parsed_tools, arg_rules):
    actual_by_name = {tool["name"]: tool["arguments"] for tool in parsed_tools}
    for tool_name, rules in (arg_rules or {}).items():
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


def _run_structured_eval(cases):
    results = []
    with _isolated_structured():
        for case in cases:
            spec = case["structured"]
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
                tool_match = _match_named_sets(tool_names, spec["tool_sets"])
                arg_match = _match_args(parsed_tools, spec.get("arg_rules")) if tool_match else False
                direct_match = _match_directness(direct, spec.get("direct"))
                passed = tool_match and arg_match and direct_match
                content_preview = (selection.get("content") or "")[:160]
            except Exception as exc:
                parsed_tools = []
                tool_names = []
                direct = False
                provider = "error"
                tool_match = False
                arg_match = False
                direct_match = False
                passed = False
                content_preview = ""
                error = str(exc)
            latency_ms = round((time.perf_counter() - start) * 1000, 1)
            results.append(
                {
                    "id": case["id"],
                    "cohort": case.get("cohort", "holdout"),
                    "prompt": case["prompt"],
                    "expected_tools": spec["tool_sets"],
                    "actual_tools": tool_names,
                    "actual_arguments": {tool["name"]: tool["arguments"] for tool in parsed_tools},
                    "provider": provider,
                    "fallback_used": provider == "groq",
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
                }
            )
    return results


def _direct_response_kind(response):
    if response == "IMESSAGE_STUB":
        return "message"
    if response == "DND STUB":
        return "dnd"
    if response == "TIMER STUB":
        return "timer"
    return None


def _run_legacy_eval(cases):
    results = []
    for case in cases:
        spec = case["legacy"]
        start = time.perf_counter()
        error = None
        call_log = []
        try:
            if legacy_runtime.is_briefing_request(case["prompt"]):
                actual_kind = "briefing"
                modules = []
                route_source = "briefing"
                message_prepass = False
                message_short_circuit = False
                search_triggered = False
                direct_response = None
            elif legacy_runtime.is_agent_request(case["prompt"]):
                actual_kind = "agent"
                modules = []
                route_source = "agent"
                message_prepass = False
                message_short_circuit = False
                search_triggered = False
                direct_response = None
            else:
                lower_prompt = case["prompt"].lower()
                classified = intent_classifier.classify_intent(case["prompt"])
                if classified is None:
                    modules = sorted(intent_classifier._keyword_fallback(lower_prompt))
                    route_source = "keyword_fallback"
                else:
                    modules = sorted(intent_classifier._sanitize_modules(classified, lower_prompt))
                    route_source = "groq_8b"
                with _isolated_legacy(case["prompt"], call_log):
                    _, direct_response = legacy_runtime._prepare_context(case["prompt"], set(modules), "")
                message_prepass = "imessage_action" in call_log
                message_short_circuit = direct_response == "IMESSAGE_STUB"
                search_triggered = "search" in call_log
                actual_kind = "conversation" if not modules and not message_prepass and not search_triggered and not direct_response else "modules"
            kind_match = actual_kind == spec.get("kind", "modules")
            module_match = True if actual_kind != "modules" else _match_named_sets(modules, spec.get("module_sets", [[]]))
            search_match = True if "search_expected" not in spec else _matches_rule(search_triggered, spec["search_expected"])
            prepass_match = True if "message_prepass" not in spec else _matches_rule(message_prepass, spec["message_prepass"])
            short_circuit_match = True if "message_short_circuit" not in spec else _matches_rule(message_short_circuit, spec["message_short_circuit"])
            passed = kind_match and module_match and search_match and prepass_match and short_circuit_match
        except Exception as exc:
            actual_kind = "error"
            modules = []
            route_source = "error"
            message_prepass = False
            message_short_circuit = False
            search_triggered = False
            direct_response = None
            kind_match = False
            module_match = False
            search_match = False
            prepass_match = False
            short_circuit_match = False
            passed = False
            error = str(exc)
        latency_ms = round((time.perf_counter() - start) * 1000, 1)
        results.append(
            {
                "id": case["id"],
                "cohort": case.get("cohort", "holdout"),
                "prompt": case["prompt"],
                "expected_legacy": spec,
                "actual_kind": actual_kind,
                "actual_modules": modules,
                "route_source": route_source,
                "message_prepass": message_prepass,
                "message_short_circuit": message_short_circuit,
                "search_triggered": search_triggered,
                "direct_response_kind": _direct_response_kind(direct_response),
                "executed_actions": call_log,
                "kind_match": kind_match,
                "module_match": module_match,
                "search_match": search_match,
                "message_prepass_match": prepass_match,
                "message_short_circuit_match": short_circuit_match,
                "passed": passed,
                "write": bool(case.get("write")),
                "multi": bool(case.get("multi")),
                "latency_ms": latency_ms,
                "error": error,
            }
        )
    return results


def _run_live_smoke(cases):
    results = []
    with _isolated_structured():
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
                        tool_messages = [
                            {
                                "role": "tool",
                                "tool_call_id": result["tool_call_id"],
                                "content": result["content"],
                            }
                            for result in tool_results
                        ]
                        final_messages = tool_runtime.build_messages(
                            case["prompt"],
                            context,
                            extra_messages=[
                                {
                                    "role": "assistant",
                                    "content": selection.get("content") or "",
                                    "tool_calls": selection.get("tool_calls") or [],
                                },
                                *tool_messages,
                            ],
                        )
                        response = tool_runtime._generate_final_response(final_messages, tool_runtime.route(case["prompt"]))
                        kind = "tool_result"
                response = (response or "").strip()
                tool_match = _match_named_sets(actual_tools, case["expected_tools"])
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
            results.append(
                {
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
                }
            )
    return results


def _summarize_structured(results):
    total = len(results)
    write_results = [result for result in results if result.get("write")]
    multi_results = [result for result in results if result.get("multi")]
    provider_counts = {}
    for result in results:
        provider_counts[result["provider"]] = provider_counts.get(result["provider"], 0) + 1
    return {
        "total": total,
        "passed": sum(result["passed"] for result in results),
        "accuracy_pct": _percent(sum(result["passed"] for result in results), total),
        "tool_match_pct": _percent(sum(result["tool_match"] for result in results), total),
        "arg_match_pct": _percent(sum(result["arg_match"] for result in results), total),
        "direct_match_pct": _percent(sum(result["direct_match"] for result in results), total),
        "fallback_count": sum(result["fallback_used"] for result in results),
        "provider_counts": provider_counts,
        "p95_latency_ms": _p95([result["latency_ms"] for result in results]),
        "write_accuracy_pct": _percent(sum(result["passed"] for result in write_results), len(write_results)),
        "multi_accuracy_pct": _percent(sum(result["passed"] for result in multi_results), len(multi_results)),
    }


def _summarize_legacy(results):
    total = len(results)
    write_results = [result for result in results if result.get("write")]
    multi_results = [result for result in results if result.get("multi")]
    source_counts = {}
    for result in results:
        source_counts[result["route_source"]] = source_counts.get(result["route_source"], 0) + 1
    return {
        "total": total,
        "passed": sum(result["passed"] for result in results),
        "accuracy_pct": _percent(sum(result["passed"] for result in results), total),
        "kind_match_pct": _percent(sum(result["kind_match"] for result in results), total),
        "module_match_pct": _percent(sum(result["module_match"] for result in results), total),
        "search_match_pct": _percent(sum(result["search_match"] for result in results), total),
        "message_prepass_match_pct": _percent(sum(result["message_prepass_match"] for result in results), total),
        "message_short_circuit_match_pct": _percent(sum(result["message_short_circuit_match"] for result in results), total),
        "source_counts": source_counts,
        "message_short_circuit_count": sum(result["message_short_circuit"] for result in results),
        "p95_latency_ms": _p95([result["latency_ms"] for result in results]),
        "write_accuracy_pct": _percent(sum(result["passed"] for result in write_results), len(write_results)),
        "multi_accuracy_pct": _percent(sum(result["passed"] for result in multi_results), len(multi_results)),
    }


def _subset(results, cohort):
    return [result for result in results if result.get("cohort") == cohort]


def _load_initial_reference():
    if not INITIAL_REPORT_PATH.exists():
        return None
    data = json.loads(INITIAL_REPORT_PATH.read_text(encoding="utf-8"))
    return data.get("summary")


def _delta(current, previous, key):
    if not current or not previous:
        return None
    if key not in current or key not in previous:
        return None
    return round(current[key] - previous[key], 1)


def main():
    matrix = _load_matrix()
    tuning_cases = matrix["tuning_cases"]
    holdout_cases = matrix["holdout_cases"]
    live_smoke_cases = matrix["live_smoke_cases"]

    structured_tuning = _run_structured_eval(tuning_cases)
    structured_holdout = _run_structured_eval(holdout_cases)
    legacy_tuning = _run_legacy_eval(tuning_cases)
    legacy_holdout = _run_legacy_eval(holdout_cases)
    live_smoke = _run_live_smoke(live_smoke_cases)

    structured_initial_summary = _summarize_structured(_subset(structured_tuning, "initial"))
    structured_adversarial_summary = _summarize_structured(_subset(structured_tuning, "adversarial"))
    structured_tuning_summary = _summarize_structured(structured_tuning)
    structured_holdout_summary = _summarize_structured(structured_holdout)
    legacy_initial_summary = _summarize_legacy(_subset(legacy_tuning, "initial"))
    legacy_adversarial_summary = _summarize_legacy(_subset(legacy_tuning, "adversarial"))
    legacy_tuning_summary = _summarize_legacy(legacy_tuning)
    legacy_holdout_summary = _summarize_legacy(legacy_holdout)
    live_smoke_summary = {
        "total": len(live_smoke),
        "passed": sum(result["passed"] for result in live_smoke),
        "accuracy_pct": _percent(sum(result["passed"] for result in live_smoke), len(live_smoke)),
        "p95_latency_ms": _p95([result["latency_ms"] for result in live_smoke]),
    }

    initial_reference = _load_initial_reference()
    initial_tuning_reference = initial_reference.get("tuning") if initial_reference else None

    report = {
        "generated_at": datetime.now().isoformat(),
        "matrix_metadata": {
            "tuning_prompt_count": len(tuning_cases),
            "holdout_prompt_count": len(holdout_cases),
            "live_smoke_count": len(live_smoke_cases),
            "cache_bypassed": True,
            "cache_bypass_strategy": {
                "structured": "tool selection invoked directly without chat/check_fast_path",
                "legacy": "module resolution and context prep invoked directly without chat/check_fast_path/llm_cache",
            },
        },
        "initial_reference": initial_reference,
        "summary": {
            "structured": {
                "initial_25": structured_initial_summary,
                "adversarial_25": structured_adversarial_summary,
                "tuning_50": structured_tuning_summary,
                "holdout_15": structured_holdout_summary,
                "live_smoke": live_smoke_summary,
            },
            "legacy": {
                "initial_25": legacy_initial_summary,
                "adversarial_25": legacy_adversarial_summary,
                "tuning_50": legacy_tuning_summary,
                "holdout_15": legacy_holdout_summary,
            },
            "comparison": {
                "structured_initial_25_vs_reference_accuracy_delta_pct": _delta(structured_initial_summary, initial_tuning_reference, "accuracy_pct"),
                "structured_full_50_vs_reference_accuracy_delta_pct": _delta(structured_tuning_summary, initial_tuning_reference, "accuracy_pct"),
                "structured_full_50_vs_reference_write_delta_pct": _delta(structured_tuning_summary, initial_tuning_reference, "write_accuracy_pct"),
                "structured_full_50_vs_reference_multi_delta_pct": _delta(structured_tuning_summary, initial_tuning_reference, "multi_accuracy_pct"),
                "structured_adversarial_25_vs_initial_25_accuracy_gap_pct": round(structured_adversarial_summary["accuracy_pct"] - structured_initial_summary["accuracy_pct"], 1),
                "legacy_full_50_vs_structured_full_50_accuracy_gap_pct": round(legacy_tuning_summary["accuracy_pct"] - structured_tuning_summary["accuracy_pct"], 1),
            },
            "gates": {
                "structured_tuning_overall_pass": structured_tuning_summary["accuracy_pct"] >= 95.0,
                "structured_write_pass": structured_tuning_summary["write_accuracy_pct"] >= 98.0,
                "structured_multi_pass": structured_tuning_summary["multi_accuracy_pct"] >= 90.0,
                "holdout_status": "baseline_only",
            },
        },
        "structured_failures": {
            "tuning": [result for result in structured_tuning if not result["passed"]],
            "holdout": [result for result in structured_holdout if not result["passed"]],
            "live_smoke": [result for result in live_smoke if not result["passed"]],
        },
        "legacy_failures": {
            "tuning": [result for result in legacy_tuning if not result["passed"]],
            "holdout": [result for result in legacy_holdout if not result["passed"]],
        },
        "structured_results": {
            "tuning": structured_tuning,
            "holdout": structured_holdout,
            "live_smoke": live_smoke,
        },
        "legacy_results": {
            "tuning": legacy_tuning,
            "holdout": legacy_holdout,
        },
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(json.dumps(report["summary"], indent=2))
    print(f"report={OUTPUT_PATH}")


if __name__ == "__main__":
    main()
