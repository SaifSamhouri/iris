import importlib.util
import json
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AUTONOMY_DIR = ROOT / "autonomy"


def _stub_module(name: str, **attrs):
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules[name] = module
    return module


def _normalize_website_url(target, assume_dot_com=False):
    value = (target or "").strip().strip('"\'').rstrip("/")
    if not value:
        return None
    if value.startswith(("http://", "https://")):
        return value
    if value.startswith("www."):
        return f"https://{value}"
    if re.match(r"^(?:[a-z0-9][a-z0-9-]*\.)+[a-z]{2,}(?:/.*)?$", value, re.I):
        return f"https://{value}"
    if assume_dot_com and re.match(r"^[a-z0-9][a-z0-9-]*$", value, re.I):
        return f"https://www.{value}.com"
    return None


class _FakeLLMResponse:
    class _Choice:
        class _Message:
            content = '{"action": "navigate", "target": "https://github.com/trending?l=python", "context": {}, "risk_level": "safe", "requires_approval": false, "reasoning": "Navigate to trending page"}'
        message = _Message()
    choices = [_Choice()]

def _mock_llm_call(*_args, **_kwargs):
    return _FakeLLMResponse()


def _load_module(module_name: str, path: Path):
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _load_planner_modules():
    autonomy_pkg = _stub_module("autonomy")
    autonomy_pkg.__path__ = [str(AUTONOMY_DIR)]

    capabilities_pkg = _stub_module("capabilities")
    capabilities_pkg.__path__ = []
    browser_mod = _stub_module("capabilities.browser", normalize_website_url=_normalize_website_url)
    common_mod = _stub_module(
        "capabilities.common",
        safe_groq_completion=_mock_llm_call,
        parse_llm_json=json.loads,
    )
    setattr(capabilities_pkg, "browser", browser_mod)
    setattr(capabilities_pkg, "common", common_mod)

    task_models = _load_module("autonomy.task_models", AUTONOMY_DIR / "task_models.py")
    setattr(autonomy_pkg, "task_models", task_models)
    task_planner = _load_module("autonomy.task_planner", AUTONOMY_DIR / "task_planner.py")
    setattr(autonomy_pkg, "task_planner", task_planner)
    return task_models, task_planner


class TaskPlannerNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.task_models, cls.task_planner = _load_planner_modules()

    def test_planner_emits_semantic_navigate_for_github_trending(self):
        # NavigationResolver now handles URL discovery at executor time.
        # The planner should emit a semantic navigate step, not a hardcoded URL.
        phase = self.task_models.TaskPhase(
            phase_id="phase_0",
            objective="Find trending Python repos on GitHub",
            success_criteria="The GitHub Trending page is open",
            backend=self.task_models.BackendType.PLAYWRIGHT,
            risk_level=self.task_models.RiskLevel.LOW,
        )

        step = self.task_planner.plan_next_step(
            phase,
            "URL: https://github.com\nLinks: 12\nVisible text: GitHub Where the world builds software...",
            [],
            task_goal="Go to github.com and find trending Python repos",
            target_sites=["https://github.com"],
        )

        self.assertIsNotNone(step)
        self.assertEqual(step.action, "navigate")
        # Target should be a semantic description or URL — not None
        self.assertIsNotNone(step.target)
        self.assertTrue(len(step.target) > 0)

    def test_prefers_explicit_destination_url_over_click_path(self):
        phase = self.task_models.TaskPhase(
            phase_id="phase_1",
            objective="Open https://example.com/dashboard and inspect the metrics page",
            success_criteria="The dashboard page is loaded",
            backend=self.task_models.BackendType.PLAYWRIGHT,
            risk_level=self.task_models.RiskLevel.LOW,
        )

        step = self.task_planner.plan_next_step(
            phase,
            "URL: https://example.com\nLinks: 4\nVisible text: Welcome home...",
            [],
            task_goal="Go to the dashboard and inspect the metrics",
            target_sites=["https://example.com"],
        )

        self.assertIsNotNone(step)
        self.assertEqual(step.action, "navigate")
        self.assertEqual(step.target, "https://example.com/dashboard")
        self.assertEqual(step.context.get("planner_hint"), "direct_url")


if __name__ == "__main__":
    unittest.main()
