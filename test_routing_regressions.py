import importlib.util
import json
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOOL_RUNTIME_PATH = ROOT / "tool_runtime.py"


def _tool_def(name: str) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": "",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
                "additionalProperties": False,
            },
        },
    }


def _extract_requested_website_url(user_message: str):
    msg = user_message.lower()
    if "github.com" in msg or re.search(r"\bgithub\b", msg):
        return "https://github.com"
    if "youtube.com" in msg or re.search(r"\byoutube\b", msg):
        return "https://youtube.com"
    if "gmail.com" in msg or re.search(r"\bgmail\b", msg):
        return "https://mail.google.com"
    return None


def _stub_module(name: str, **attrs):
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules[name] = module
    return module


def _install_runtime_stubs():
    autonomy_pkg = _stub_module("autonomy")
    autonomy_pkg.__path__ = []

    task_store_mod = _stub_module(
        "autonomy.task_store",
        restore_active_tasks_from_disk=lambda: None,
        get_current_active_task=lambda: None,
        get_active_task=lambda *_args, **_kwargs: None,
    )
    setattr(autonomy_pkg, "task_store", task_store_mod)

    class DummyTaskController:
        def __init__(self):
            self.active_session = None

        def get_active_task(self):
            return None

    _stub_module("autonomy.task_controller", TaskController=DummyTaskController)
    _stub_module("autonomy.task_context", build_active_task_context=lambda *_args, **_kwargs: "")

    capabilities_pkg = _stub_module("capabilities")
    capabilities_pkg.__path__ = []
    browser_mod = _stub_module("capabilities.browser", extract_requested_website_url=_extract_requested_website_url)
    common_mod = _stub_module("capabilities.common", safe_groq_completion=lambda *_args, **_kwargs: None)
    setattr(capabilities_pkg, "browser", browser_mod)
    setattr(capabilities_pkg, "common", common_mod)

    _stub_module("dotenv", load_dotenv=lambda: None)
    _stub_module("context_builder", build_classifier_context=lambda: "", build_context=lambda *_args, **_kwargs: "", needs_memory=lambda *_args, **_kwargs: False)
    _stub_module("daily_context", record_conversation=lambda *_args, **_kwargs: None)
    _stub_module("interaction_context", last_used_computer_control_tool=lambda *_args, **_kwargs: False, record_tool_turn=lambda *_args, **_kwargs: None)
    _stub_module("legacy_runtime", build_messages=lambda *_args, **_kwargs: [], finalize_chat=lambda *_args, **_kwargs: None, chat=lambda *_args, **_kwargs: "", chat_stream=lambda *_args, **_kwargs: iter(()))
    _stub_module("llm_client", _DSML_BLOCK_RE=re.compile(""), _stream_with_fallback=lambda *_args, **_kwargs: iter(()), call_claude_reasoning=lambda *_args, **_kwargs: None, call_deepseek=lambda *_args, **_kwargs: {}, call_with_fast_fallback=lambda *_args, **_kwargs: {}, call_with_fallback=lambda *_args, **_kwargs: {}, call_with_tools=lambda *_args, **_kwargs: {"tool_calls": [], "provider": "stub"})
    _stub_module("logging_utils", configure_logging=lambda: None)
    _stub_module("memory", add_rule=lambda *_args, **_kwargs: None, cleanup_old_memories=lambda *_args, **_kwargs: None, load_recent_context=lambda *_args, **_kwargs: "", retrieve_memory=lambda *_args, **_kwargs: "", save_memory=lambda *_args, **_kwargs: None)
    _stub_module("oauth_manager", oauth_action=lambda *_args, **_kwargs: None)
    _stub_module("personality", IRIS_PERSONALITY="", route=lambda *_args, **_kwargs: "assistant")
    _stub_module("response_cache", check_fast_path=lambda *_args, **_kwargs: None)
    _stub_module("session_tracker", start_tracking=lambda *_args, **_kwargs: None)
    _stub_module("system_control", start_smart_reply_monitor=lambda *_args, **_kwargs: None)
    _stub_module("tool_dispatcher", execute_tool_calls=lambda *_args, **_kwargs: [])
    _stub_module(
        "tool_registry",
        get_tool_definitions=lambda: [
            _tool_def("open_url"),
            _tool_def("start_autonomous_task"),
            _tool_def("search_youtube"),
        ],
        get_tool_response_mode=lambda *_args, **_kwargs: "direct",
    )
    _stub_module("world_model", get_world_model_context=lambda *_args, **_kwargs: "")


def _load_tool_runtime():
    _install_runtime_stubs()
    sys.modules.pop("tool_runtime", None)
    spec = importlib.util.spec_from_file_location("tool_runtime", TOOL_RUNTIME_PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules["tool_runtime"] = module
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class RoutingRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool_runtime = _load_tool_runtime()

    def _select(self, prompt: str):
        selection = self.tool_runtime._select_tool_call(prompt, [], "")
        tool_calls = selection.get("tool_calls") or []
        parsed = []
        for tool_call in tool_calls:
            function = tool_call.get("function") or {}
            parsed.append(
                {
                    "name": function.get("name"),
                    "arguments": json.loads(function.get("arguments") or "{}"),
                }
            )
        return parsed

    def test_simple_github_open_routes_to_open_url(self):
        parsed = self._select("go to github.com")
        self.assertEqual([tool["name"] for tool in parsed], ["open_url"])
        self.assertIn("github.com", parsed[0]["arguments"]["url"])

    def test_multistep_github_goal_routes_to_start_autonomous_task(self):
        prompt = "go to github.com and find trending Python repos"
        parsed = self._select(prompt)
        self.assertEqual([tool["name"] for tool in parsed], ["start_autonomous_task"])
        self.assertEqual(parsed[0]["arguments"]["goal"], prompt)

    def test_specialized_youtube_search_still_routes_to_search_youtube(self):
        parsed = self._select("open YouTube and search for Detroit Lions highlights")
        self.assertEqual([tool["name"] for tool in parsed], ["search_youtube"])


if __name__ == "__main__":
    unittest.main()
