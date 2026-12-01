"""
Nightly test runner for IrisOS.

Run overnight to exercise all capabilities, detect regressions,
and generate a morning report for Iris to brief you on.

Usage:
    python nightly_runner.py
    python nightly_runner.py --report-only   (just print last report)
"""

import argparse
import importlib
import json
import re
import sys
import time
import traceback
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable, List, Optional

REPORT_PATH = Path.home() / ".iris" / "nightly_report.json"
REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)


# ── Result model ─────────────────────────────────────────────────────────────

@dataclass
class TestResult:
    name: str
    category: str
    passed: bool
    duration_ms: float
    error: Optional[str] = None
    detail: Optional[str] = None


@dataclass
class NightlyReport:
    run_at: float = field(default_factory=time.time)
    total: int = 0
    passed: int = 0
    failed: int = 0
    results: List[dict] = field(default_factory=list)
    summary: str = ""

    def add(self, result: TestResult):
        self.total += 1
        if result.passed:
            self.passed += 1
        else:
            self.failed += 1
        self.results.append(asdict(result))

    def build_summary(self) -> str:
        lines = [f"Nightly run: {self.passed}/{self.total} passed"]
        failures = [r for r in self.results if not r["passed"]]
        if failures:
            lines.append(f"{len(failures)} failure(s):")
            for r in failures:
                lines.append(f"  - [{r['category']}] {r['name']}: {r['error']}")
        else:
            lines.append("All tests passed.")
        self.summary = "\n".join(lines)
        return self.summary


# ── Test runner ───────────────────────────────────────────────────────────────

def run_test(name: str, category: str, fn: Callable) -> TestResult:
    start = time.time()
    try:
        detail = fn()
        ms = (time.time() - start) * 1000
        print(f"  ✓ {name} ({ms:.0f}ms)")
        return TestResult(name=name, category=category, passed=True,
                          duration_ms=ms, detail=str(detail) if detail else None)
    except Exception as exc:
        ms = (time.time() - start) * 1000
        err = f"{type(exc).__name__}: {exc}"
        print(f"  ✗ {name} ({ms:.0f}ms) — {err}")
        return TestResult(name=name, category=category, passed=False,
                          duration_ms=ms, error=err,
                          detail=traceback.format_exc())


def run_category(report: NightlyReport, category: str, tests: list):
    print(f"\n[{category}]")
    for name, fn in tests:
        result = run_test(name, category, fn)
        report.add(result)


# ── Test suites ───────────────────────────────────────────────────────────────

def tests_imports():
    """All critical modules must import without error."""
    modules = [
        "tool_runtime",
        "brain",
        "personality",
        "memory",
        "context_builder",
        "response_cache",
        "tool_registry",
        "tool_dispatcher",
        "llm_client",
        "daily_context",
        "interaction_context",
        "autonomy.task_models",
        "autonomy.task_store",
        "autonomy.task_controller",
        "autonomy.task_planner",
        "autonomy.task_executor",
        "autonomy.action_types",
        "autonomy.action_validator",
        "autonomy.action_verifier",
        "autonomy.credential_vault",
        "autonomy.login_detector",
        "autonomy.auto_login",
        "capabilities.keychain",
        "capabilities.browser",
        "capabilities.screen",
        "capabilities.files",
        "capabilities.timer",
    ]
    results = []
    for mod in modules:
        results.append((f"import {mod}", lambda m=mod: importlib.import_module(m)))
    return results


def tests_syntax():
    """All Python files must compile cleanly."""
    import py_compile
    root = Path(__file__).parent
    results = []
    skip_dirs = {"venv", "__pycache__", "frontend", "node_modules"}

    def check(path):
        def _check(p=path):
            py_compile.compile(str(p), doraise=True)
        return _check

    for py_file in root.rglob("*.py"):
        if any(d in py_file.parts for d in skip_dirs):
            continue
        rel = py_file.relative_to(root)
        results.append((str(rel), check(py_file)))
    return results


def tests_routing():
    """Routing regression tests."""
    from personality import route
    from capabilities.browser import extract_requested_website_url

    cases = [
        ("route: 'what time is it' → fast", lambda: assert_eq(route("what time is it"), "fast")),
        ("route: 'explain quantum computing' → deep/balanced", lambda: assert_truthy(route("explain quantum computing") in ("deep", "balanced"))),
        ("extract URL: reddit.com", lambda: assert_truthy(extract_requested_website_url("go to reddit.com"))),
        ("extract URL: no URL", lambda: assert_none(extract_requested_website_url("what time is it"))),
    ]
    return cases


def tests_action_system():
    """Typed action contract tests."""
    from autonomy.action_types import (
        NavigateAction, ClickAction, FillAction, WaitAction, WaitKind, parse_typed_action
    )
    from autonomy.action_validator import validate_action

    def test_navigate():
        a = NavigateAction(url="https://reddit.com")
        d = a.to_dict()
        assert d["action"] == "navigate" and d["target"] == "https://reddit.com"

    def test_click():
        a = ClickAction(selector="#btn", fallback_text="Submit")
        d = a.to_dict()
        assert d["context"]["fallback_text"] == "Submit"

    def test_fill():
        a = FillAction(selector="#email", value="x@x.com")
        d = a.to_dict()
        assert d["context"]["value"] == "x@x.com"

    def test_wait():
        a = WaitAction(kind=WaitKind.SELECTOR, value=".loaded")
        d = a.to_dict()
        assert d["target"] == "selector:.loaded"

    def test_parse():
        p = parse_typed_action({"action": "navigate", "target": "https://x.com", "context": {}})
        assert p is not None and p.url == "https://x.com"

    def test_validator_valid():
        ok, err = validate_action("navigate", "https://x.com", {})
        assert ok

    def test_validator_invalid():
        ok, err = validate_action("navigate", "", {})
        assert not ok

    def test_validator_fill_no_value():
        ok, err = validate_action("fill", "#email", {})
        assert not ok

    return [
        ("NavigateAction roundtrip", test_navigate),
        ("ClickAction fallback_text", test_click),
        ("FillAction value in context", test_fill),
        ("WaitAction selector format", test_wait),
        ("parse_typed_action roundtrip", test_parse),
        ("validator: valid navigate", test_validator_valid),
        ("validator: empty target rejected", test_validator_invalid),
        ("validator: fill without value rejected", test_validator_fill_no_value),
    ]


def tests_loop_detector():
    """Loop detection and action verification."""
    from autonomy.action_verifier import (
        LoopDetector, ActionSignature, compute_page_fingerprint, verify_action_effect
    )

    def test_fingerprint():
        fp1 = compute_page_fingerprint("https://x.com", "X", "hello")
        fp2 = compute_page_fingerprint("https://x.com", "X", "hello")
        fp3 = compute_page_fingerprint("https://x.com", "X", "different")
        assert fp1 == fp2 and fp1 != fp3

    def test_loop_breaks():
        d = LoopDetector(max_attempts=3)
        sig = ActionSignature("click", ".btn", "https://x.com", "abc", "test")
        for _ in range(3):
            assert not d.should_break_loop(sig)[0]
            d.record_attempt(sig, False)
        assert d.should_break_loop(sig)[0]

    def test_success_resets():
        d = LoopDetector(max_attempts=2)
        sig = ActionSignature("click", ".btn", "https://x.com", "abc", "test")
        d.record_attempt(sig, False)
        d.record_attempt(sig, False)
        assert d.should_break_loop(sig)[0]
        d.record_attempt(sig, True)
        assert not d.should_break_loop(sig)[0]

    def test_verify_navigate_success():
        ok, _ = verify_action_effect(
            "navigate", "https://reddit.com",
            {"url": "https://google.com"}, {"url": "https://reddit.com/hot"}, {"ok": True}
        )
        assert ok

    def test_verify_navigate_wrong_domain():
        ok, err = verify_action_effect(
            "navigate", "https://reddit.com",
            {"url": "https://google.com"}, {"url": "https://google.com/search"}, {"ok": True}
        )
        assert not ok

    return [
        ("fingerprint deterministic", test_fingerprint),
        ("loop breaks after max_attempts", test_loop_breaks),
        ("success resets counter", test_success_resets),
        ("navigate verify: right domain", test_verify_navigate_success),
        ("navigate verify: wrong domain", test_verify_navigate_wrong_domain),
    ]


def tests_task_controller():
    """TaskController lifecycle."""
    from autonomy.task_controller import TaskController
    from autonomy.task_models import TaskStatus

    def test_create():
        c = TaskController()
        session, msg = c.start_task("test goal", timeout_seconds=60, max_steps=5)
        assert session.session_id.startswith("task_")
        assert session.goal == "test goal"
        assert session.max_steps == 5
        c.cancel_task()

    def test_timeout_cap():
        c = TaskController()
        session, _ = c.start_task("test", timeout_seconds=99999)
        assert session.timeout_seconds == 1800.0
        c.cancel_task()

    def test_target_sites():
        c = TaskController()
        session, _ = c.start_task("go to reddit.com and find the top post")
        assert "https://reddit.com" in session.target_sites
        c.cancel_task()

    def test_cancel():
        c = TaskController()
        c.start_task("test")
        msg = c.cancel_task()
        assert "Cancelled" in msg

    return [
        ("session creation", test_create),
        ("timeout capped at 1800s", test_timeout_cap),
        ("target sites extracted", test_target_sites),
        ("cancel returns message", test_cancel),
    ]


def tests_credential_vault():
    """Credential vault key normalization and listing."""
    from autonomy.credential_vault import _site_key, list_sites

    def test_keys():
        assert _site_key("d2l.msu.edu") == "iris.credential.msu.edu"
        assert _site_key("https://www.reddit.com") == "iris.credential.reddit.com"
        assert _site_key("github.com") == "iris.credential.github.com"

    def test_list():
        sites = list_sites()
        assert isinstance(sites, list)

    return [
        ("site key normalization", test_keys),
        ("list_sites returns list", test_list),
    ]


def tests_login_detector():
    """Login page detection."""
    from autonomy.login_detector import is_login_page

    cases = [
        ("login URL detected", lambda: assert_truthy(
            is_login_page("https://d2l.msu.edu/d2l/login", "Login", ""))),
        ("normal page not login", lambda: assert_falsy(
            is_login_page("https://reddit.com", "Reddit", "welcome to reddit"))),
        ("password keyword triggers", lambda: assert_truthy(
            is_login_page("https://example.com", "Account", "enter your password to log in"))),
    ]
    return cases


def tests_tool_runtime_functions():
    """Critical tool_runtime functions must exist."""
    import ast
    src = Path("tool_runtime.py").read_text()
    tree = ast.parse(src)
    defined = {n.name for n in ast.walk(tree)
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    required = [
        "chat", "chat_stream", "build_messages", "finalize_chat",
        "_get_relevant_memories", "_prepare_turn", "_split_sentences",
        "_handle_credential_command", "_save_credential_flow",
    ]

    cases = []
    for fn in required:
        cases.append((f"tool_runtime.{fn} defined",
                       lambda f=fn: assert_truthy(f in defined, f"{f} is missing")))
    return cases


def tests_memory():
    """Memory system basics."""
    def _import_and_test_personal():
        from context_builder import needs_memory
        assert needs_memory("what did I tell you about my schedule")

    def _import_and_test_skip():
        from context_builder import needs_memory
        assert not needs_memory("what time is it")

    return [
        ("needs_memory: personal question", _import_and_test_personal),
        ("needs_memory: time query skipped", _import_and_test_skip),
    ]


# ── Helpers ───────────────────────────────────────────────────────────────────

def assert_eq(a, b):
    assert a == b, f"expected {b!r}, got {a!r}"

def assert_truthy(val, msg="expected truthy"):
    assert val, msg

def assert_falsy(val):
    assert not val

def assert_none(val):
    assert val is None, f"expected None, got {val!r}"


# ── Main ──────────────────────────────────────────────────────────────────────

def run_all() -> NightlyReport:
    report = NightlyReport()
    start = time.time()

    print("=" * 60)
    print("IrisOS Nightly Test Runner")
    print(f"Started: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    # Syntax first — if files don't compile, stop
    run_category(report, "Syntax", tests_syntax())

    syntax_failures = [r for r in report.results if not r["passed"] and r["category"] == "Syntax"]
    if syntax_failures:
        print(f"\n⛔ {len(syntax_failures)} syntax error(s) — skipping remaining tests")
        report.build_summary()
        return report

    run_category(report, "Imports", tests_imports())
    run_category(report, "Routing", tests_routing())
    run_category(report, "Action System", tests_action_system())
    run_category(report, "Loop Detector", tests_loop_detector())
    run_category(report, "Task Controller", tests_task_controller())
    run_category(report, "Credential Vault", tests_credential_vault())
    run_category(report, "Login Detector", tests_login_detector())
    run_category(report, "Tool Runtime", tests_tool_runtime_functions())
    run_category(report, "Memory", tests_memory())

    elapsed = time.time() - start
    report.build_summary()

    print("\n" + "=" * 60)
    print(report.summary)
    print(f"Total time: {elapsed:.1f}s")
    print("=" * 60)

    return report


def save_report(report: NightlyReport):
    REPORT_PATH.write_text(json.dumps(asdict(report), indent=2))
    print(f"\nReport saved: {REPORT_PATH}")


def print_last_report():
    if not REPORT_PATH.exists():
        print("No report found. Run without --report-only first.")
        return
    data = json.loads(REPORT_PATH.read_text())
    print(data.get("summary", "No summary available."))
    print(f"\nRun at: {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(data.get('run_at', 0)))}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--report-only", action="store_true", help="Print last report without running tests")
    args = parser.parse_args()

    if args.report_only:
        print_last_report()
    else:
        report = run_all()
        save_report(report)
        sys.exit(0 if report.failed == 0 else 1)
