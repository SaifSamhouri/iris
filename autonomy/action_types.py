"""
Typed action schema for autonomous browser tasks.

Replaces freeform string actions with structured, validated action types.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


class ActionType(Enum):
    NAVIGATE = "navigate"
    CLICK = "click"
    FILL = "fill"
    PRESS_KEY = "press_key"
    WAIT = "wait"
    EXTRACT = "extract"
    SUBMIT = "submit"
    DONE = "done"


class WaitKind(Enum):
    LOAD = "load"
    NETWORKIDLE = "networkidle"
    SELECTOR = "selector"
    TEXT = "text"
    URL = "url"


class ExtractKind(Enum):
    URL = "url"
    TITLE = "title"
    TEXT = "text"
    LINKS = "links"
    FORMS = "forms"
    ALL = "all"


# Standalone dataclasses — no inheritance to avoid Python 3.10+ field ordering issues

@dataclass
class NavigateAction:
    url: str
    context: Dict[str, Any] = field(default_factory=dict)
    action_type: ActionType = field(default=ActionType.NAVIGATE, init=False)

    def to_dict(self) -> Dict[str, Any]:
        return {"action": self.action_type.value, "target": self.url, "context": self.context}


@dataclass
class ClickAction:
    selector: str
    fallback_text: Optional[str] = None
    context: Dict[str, Any] = field(default_factory=dict)
    action_type: ActionType = field(default=ActionType.CLICK, init=False)

    def to_dict(self) -> Dict[str, Any]:
        ctx = {**self.context}
        if self.fallback_text:
            ctx["fallback_text"] = self.fallback_text
        return {"action": self.action_type.value, "target": self.selector, "context": ctx}


@dataclass
class FillAction:
    selector: str
    value: str
    context: Dict[str, Any] = field(default_factory=dict)
    action_type: ActionType = field(default=ActionType.FILL, init=False)

    def to_dict(self) -> Dict[str, Any]:
        ctx = {**self.context, "value": self.value}
        return {"action": self.action_type.value, "target": self.selector, "context": ctx}


@dataclass
class PressKeyAction:
    key: str
    context: Dict[str, Any] = field(default_factory=dict)
    action_type: ActionType = field(default=ActionType.PRESS_KEY, init=False)

    def to_dict(self) -> Dict[str, Any]:
        return {"action": self.action_type.value, "target": self.key, "context": self.context}


@dataclass
class WaitAction:
    kind: WaitKind
    value: Optional[str] = None
    context: Dict[str, Any] = field(default_factory=dict)
    action_type: ActionType = field(default=ActionType.WAIT, init=False)

    def to_dict(self) -> Dict[str, Any]:
        target = f"{self.kind.value}:{self.value}" if self.value else self.kind.value
        return {"action": self.action_type.value, "target": target, "context": self.context}


@dataclass
class ExtractAction:
    kind: ExtractKind
    selector: Optional[str] = None
    context: Dict[str, Any] = field(default_factory=dict)
    action_type: ActionType = field(default=ActionType.EXTRACT, init=False)

    def to_dict(self) -> Dict[str, Any]:
        target = self.selector if self.selector else self.kind.value
        return {"action": self.action_type.value, "target": target, "context": self.context}


@dataclass
class SubmitAction:
    form_selector: Optional[str] = None
    context: Dict[str, Any] = field(default_factory=dict)
    action_type: ActionType = field(default=ActionType.SUBMIT, init=False)

    def to_dict(self) -> Dict[str, Any]:
        return {"action": self.action_type.value, "target": self.form_selector or "", "context": self.context}


@dataclass
class DoneAction:
    result: Optional[str] = None
    context: Dict[str, Any] = field(default_factory=dict)
    action_type: ActionType = field(default=ActionType.DONE, init=False)

    def to_dict(self) -> Dict[str, Any]:
        ctx = {**self.context}
        if self.result:
            ctx["result"] = self.result
        return {"action": self.action_type.value, "target": "", "context": ctx}


TypedAction = NavigateAction | ClickAction | FillAction | PressKeyAction | WaitAction | ExtractAction | SubmitAction | DoneAction


def parse_typed_action(action_dict: Dict[str, Any]) -> Optional[object]:
    action_str = action_dict.get("action", "")
    target = action_dict.get("target", "")
    context = action_dict.get("context", {}) or {}

    try:
        action_type = ActionType(action_str)
    except ValueError:
        return None

    if action_type == ActionType.NAVIGATE:
        return NavigateAction(url=target, context=context)
    elif action_type == ActionType.CLICK:
        return ClickAction(selector=target, fallback_text=context.get("fallback_text"), context=context)
    elif action_type == ActionType.FILL:
        return FillAction(selector=target, value=context.get("value", ""), context=context)
    elif action_type == ActionType.PRESS_KEY:
        return PressKeyAction(key=target, context=context)
    elif action_type == ActionType.WAIT:
        if ":" in target:
            kind_str, value = target.split(":", 1)
            try:
                return WaitAction(kind=WaitKind(kind_str), value=value, context=context)
            except ValueError:
                pass
        try:
            return WaitAction(kind=WaitKind(target), context=context)
        except ValueError:
            return None
    elif action_type == ActionType.EXTRACT:
        try:
            return ExtractAction(kind=ExtractKind(target), context=context)
        except ValueError:
            return ExtractAction(kind=ExtractKind.TEXT, selector=target, context=context)
    elif action_type == ActionType.SUBMIT:
        return SubmitAction(form_selector=target if target else None, context=context)
    elif action_type == ActionType.DONE:
        return DoneAction(result=context.get("result"), context=context)

    return None
