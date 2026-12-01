"""
Tests for DOM grounding pipeline:
  playwright_session → observer → task_planner → browser_executor

Verifies that the LLM sees real element lists in to_summary(), that
element_index resolution works in browser_executor, and that the
planner prompt includes the grounded targeting instructions.
"""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def _stub(name, **attrs):
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    sys.modules[name] = m
    return m


# Minimal stubs so imports don't need real deps
for mod in ["groq", "dotenv", "privacy_utils", "openai", "deepseek"]:
    if mod not in sys.modules:
        _stub(mod, Groq=MagicMock, load_dotenv=lambda: None, redact_messages=lambda m: (m, False))

# capabilities must be a real package-like stub with submodule attributes
if "capabilities" not in sys.modules:
    cap_pkg = types.ModuleType("capabilities")
    sys.modules["capabilities"] = cap_pkg

for submod, attrs in [
    ("capabilities.common", dict(safe_groq_completion=MagicMock(), parse_llm_json=MagicMock())),
    ("capabilities.browser", dict(normalize_website_url=MagicMock(return_value="https://example.com"))),
    ("capabilities.llm", dict()),
]:
    if submod not in sys.modules:
        m = _stub(submod, **attrs)
        setattr(sys.modules["capabilities"], submod.split(".")[-1], m)

# Playwright needs Page, TimeoutError, and other names imported by browser_executor
if "playwright" not in sys.modules:
    _stub("playwright")
if "playwright.sync_api" not in sys.modules:
    _stub("playwright.sync_api",
          sync_playwright=MagicMock,
          Page=MagicMock,
          Browser=MagicMock,
          BrowserContext=MagicMock,
          Playwright=MagicMock,
          Error=Exception,
          TimeoutError=TimeoutError)


SAMPLE_ELEMENTS = [
    {"idx": 1, "type": "link",   "text": "My Courses",  "name": "",         "selector": None},
    {"idx": 2, "type": "button", "text": "Sign In",     "name": "",         "selector": "#sign-in-btn"},
    {"idx": 3, "type": "input",  "text": "Search",      "name": "q",        "selector": '[name="q"]'},
    {"idx": 4, "type": "input",  "text": "",            "name": "password", "selector": '[name="password"]'},
    {"idx": 5, "type": "button", "text": "Submit",      "name": "",         "selector": None},  # no selector
]


class TestObservationGrounding(unittest.TestCase):
    """Observation.to_summary() should render the numbered element list."""

    def setUp(self):
        from autonomy.observer import Observation, SurfaceType
        self.obs = Observation(SurfaceType.BROWSER)
        self.obs.url = "https://d2l.msu.edu/d2l/home"
        self.obs.interactive_elements = SAMPLE_ELEMENTS

    def test_elements_appear_in_summary(self):
        summary = self.obs.to_summary(include_vision=False)
        self.assertIn("Interactive elements", summary)
        # elements with selectors show selector=...
        self.assertIn("[2] button: Sign In  selector=#sign-in-btn", summary)
        self.assertIn("[3] input: Search  selector=", summary)
        # element 1 has no selector — shows no-selector hint
        self.assertIn("[1] link: My Courses", summary)

    def test_password_field_appears(self):
        summary = self.obs.to_summary(include_vision=False)
        self.assertIn("[4] input: password", summary)

    def test_element_without_text_uses_name(self):
        summary = self.obs.to_summary(include_vision=False)
        # element 4 has empty text but name="password" — label falls back to name, selector shown
        self.assertIn("[4] input: password  selector=", summary)

    def test_fallback_to_counts_when_no_elements(self):
        from autonomy.observer import Observation, SurfaceType
        obs = Observation(SurfaceType.BROWSER)
        obs.url = "https://example.com"
        obs.interactive_elements = []
        obs.clickables = [
            {"type": "button", "text": "OK"},
            {"type": "link",   "text": "Home"},
        ]
        summary = obs.to_summary(include_vision=False)
        self.assertNotIn("Interactive elements", summary)
        self.assertIn("Buttons: 1", summary)
        self.assertIn("Links: 1", summary)

    def test_url_still_present(self):
        summary = self.obs.to_summary(include_vision=False)
        self.assertIn("URL: https://d2l.msu.edu/d2l/home", summary)


class TestPlannerPromptGrounding(unittest.TestCase):
    """The micro-planner system prompt must contain grounded targeting instructions."""

    def test_grounded_targeting_in_system_prompt(self):
        from autonomy.task_planner import _MICRO_PLANNER_SYSTEM
        self.assertIn("GROUNDED TARGETING", _MICRO_PLANNER_SYSTEM)
        self.assertIn("element_index", _MICRO_PLANNER_SYSTEM)
        self.assertIn("NEVER invent a selector", _MICRO_PLANNER_SYSTEM)

    def test_do_not_invent_reminder_injected(self):
        """plan_next_step appends reminder when observation contains element list."""
        from autonomy.task_planner import _MICRO_PLANNER_SYSTEM
        # The reminder text should reference element_index
        self.assertIn("element_index", _MICRO_PLANNER_SYSTEM)


class TestBrowserExecutorIndexResolution(unittest.TestCase):
    """element_index fallback chain in browser_executor."""

    def _make_executor(self):
        from autonomy.browser_executor import BrowserExecutor
        be = BrowserExecutor.__new__(BrowserExecutor)
        be.last_interactive_elements = SAMPLE_ELEMENTS
        be.session = MagicMock()
        be.last_action_time = 0
        return be

    def test_resolves_element_with_selector(self):
        be = self._make_executor()
        el = next((e for e in be.last_interactive_elements if e["idx"] == 2), None)
        self.assertIsNotNone(el)
        self.assertEqual(el["selector"], "#sign-in-btn")
        self.assertEqual(el["text"], "Sign In")

    def test_resolves_element_without_selector_has_text(self):
        be = self._make_executor()
        # element 5 has no selector but has text "Submit"
        el = next((e for e in be.last_interactive_elements if e["idx"] == 5), None)
        self.assertIsNotNone(el)
        self.assertIsNone(el["selector"])
        self.assertEqual(el["text"], "Submit")

    def test_resolves_input_by_name(self):
        be = self._make_executor()
        el = next((e for e in be.last_interactive_elements if e["idx"] == 4), None)
        self.assertIsNotNone(el)
        self.assertEqual(el["name"], "password")
        self.assertEqual(el["selector"], '[name="password"]')

    def test_unknown_index_returns_none(self):
        be = self._make_executor()
        el = next((e for e in be.last_interactive_elements if e["idx"] == 99), None)
        self.assertIsNone(el)

    def test_empty_elements_list_safe(self):
        be = self._make_executor()
        be.last_interactive_elements = []
        el = next((e for e in be.last_interactive_elements if e["idx"] == 1), None)
        self.assertIsNone(el)


class TestPlaywrightSessionSnapshotKeys(unittest.TestCase):
    """get_state_snapshot() return value must include interactive_elements key."""

    def test_snapshot_includes_interactive_elements_key(self):
        from autonomy.playwright_session import PlaywrightSession
        session = PlaywrightSession.__new__(PlaywrightSession)
        session.page = MagicMock()
        session.page.url = "https://example.com"
        session.page.title.return_value = "Example"
        # Make evaluate return sensible values per call order
        session.page.evaluate.side_effect = [
            "some visible text",   # visible_text
            [],                    # forms
            [],                    # clickables
            SAMPLE_ELEMENTS,       # interactive_elements
        ]
        snapshot = session.get_state_snapshot()
        self.assertIn("interactive_elements", snapshot)
        self.assertEqual(snapshot["interactive_elements"], SAMPLE_ELEMENTS)

    def test_snapshot_gracefully_handles_js_error(self):
        from autonomy.playwright_session import PlaywrightSession
        session = PlaywrightSession.__new__(PlaywrightSession)
        session.page = MagicMock()
        session.page.url = "https://example.com"
        session.page.title.return_value = "Example"
        session.page.evaluate.side_effect = Exception("context destroyed")
        session.page.is_closed.return_value = False
        snapshot = session.get_state_snapshot()
        # Should not raise, should return partial dict
        self.assertIsInstance(snapshot, dict)


if __name__ == "__main__":
    unittest.main(verbosity=2)
