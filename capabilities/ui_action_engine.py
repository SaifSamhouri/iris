"""
Unified UI Action Engine — strategy ladder for screen control.

Strategy ladder (in order of preference):
1. Browser DOM / JavaScript (chrome_click_element, chrome_fill_input)
2. macOS Accessibility tree (click_button, set_text_field_by_name)
3. Keyboard shortcuts (press_hotkey)
4. OCR / text anchoring (not yet implemented)
5. Vision-based coordinate clicking (find_and_click fallback)

This engine automatically chooses the best method for a UI action instead of
relying on LLM tool selection.
"""

import json
import subprocess
import os
from typing import Optional, Dict, Any, List
from dataclasses import dataclass


@dataclass
class UIActionResult:
    """Structured result from a UI action attempt."""
    ok: bool
    method: str  # "dom", "ax", "shortcut", "ocr", "vision"
    action: str  # "click", "type", "menu", "drag", "submit", "verify"
    target: str  # description of what was targeted
    app: Optional[str] = None  # app name if applicable
    details: Optional[Dict[str, Any]] = None  # method-specific details
    retryable: bool = False
    confidence: float = 0.0
    error_message: Optional[str] = None


def _get_frontmost_app() -> Optional[str]:
    """Get the name of the frontmost application."""
    try:
        script = '''
        tell application "System Events"
            return name of first application process whose frontmost is true
        end tell
        '''
        result = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=5
        )
        return result.stdout.strip() if result.returncode == 0 else None
    except Exception:
        return None


def _is_chrome_frontmost() -> bool:
    """Check if Google Chrome is the frontmost app."""
    app = _get_frontmost_app()
    return app and "chrome" in app.lower()


def _is_finder_frontmost() -> bool:
    """Check if Finder is the frontmost app."""
    app = _get_frontmost_app()
    return app and "finder" in app.lower()


def _is_settings_frontmost() -> bool:
    """Check if System Settings is the frontmost app."""
    app = _get_frontmost_app()
    return app and ("system settings" in app.lower() or "system preferences" in app.lower())


def _is_messages_frontmost() -> bool:
    """Check if Messages or Mail is the frontmost app."""
    app = _get_frontmost_app()
    return app and ("messages" in app.lower() or "mail" in app.lower())


def _is_docs_frontmost() -> bool:
    """Check if Microsoft Word or Google Docs is the frontmost app."""
    app = _get_frontmost_app()
    if not app:
        return False
    app_lower = app.lower()
    return "word" in app_lower or "microsoft word" in app_lower or ("docs" in app_lower and "google" in app_lower)


def _try_dom_click(selector: str) -> UIActionResult:
    """Try to click via Chrome DOM selector."""
    try:
        from accessibility import chrome_click_element
        result = chrome_click_element(selector)
        if "clicked" in result.lower():
            return UIActionResult(
                ok=True,
                method="dom",
                action="click",
                target=selector,
                app="Chrome",
                details={"selector": selector},
                confidence=0.95,
            )
        return UIActionResult(
            ok=False,
            method="dom",
            action="click",
            target=selector,
            app="Chrome",
            details={"selector": selector},
            retryable=True,
            confidence=0.3,
            error_message=f"DOM click failed: {result}",
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="dom",
            action="click",
            target=selector,
            app="Chrome",
            details={"selector": selector},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_dom_fill(selector: str, value: str) -> UIActionResult:
    """Try to fill an input via Chrome DOM selector."""
    try:
        from accessibility import chrome_fill_input
        result = chrome_fill_input(selector, value)
        if "filled" in result.lower():
            return UIActionResult(
                ok=True,
                method="dom",
                action="type",
                target=selector,
                app="Chrome",
                details={"selector": selector, "value": value},
                confidence=0.95,
            )
        return UIActionResult(
            ok=False,
            method="dom",
            action="type",
            target=selector,
            app="Chrome",
            details={"selector": selector, "value": value},
            retryable=True,
            confidence=0.3,
            error_message=f"DOM fill failed: {result}",
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="dom",
            action="type",
            target=selector,
            app="Chrome",
            details={"selector": selector, "value": value},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_dom_click_text(text: str) -> UIActionResult:
    """Try to click a Chrome element by visible text via the app adapter."""
    try:
        from capabilities.apps.chrome_adapter import ChromeAdapter
        result = ChromeAdapter().click_text(text)
        if "clicked" in result.lower():
            return UIActionResult(
                ok=True,
                method="dom",
                action="click",
                target=text,
                app="Chrome",
                details={"text": text},
                confidence=0.92,
            )
        return UIActionResult(
            ok=False,
            method="dom",
            action="click",
            target=text,
            app="Chrome",
            details={"text": text},
            retryable=True,
            confidence=0.2,
            error_message=f"DOM text click failed: {result}",
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="dom",
            action="click",
            target=text,
            app="Chrome",
            details={"text": text},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_dom_fill_by_placeholder(field_description: str, value: str) -> UIActionResult:
    """Try to fill a Chrome field by placeholder/aria-label via the app adapter."""
    try:
        from capabilities.apps.chrome_adapter import ChromeAdapter
        result = ChromeAdapter().fill_input_by_placeholder(field_description, value)
        if "filled" in result.lower():
            return UIActionResult(
                ok=True,
                method="dom",
                action="type",
                target=field_description,
                app="Chrome",
                details={"field_description": field_description, "value": value},
                confidence=0.9,
            )
        return UIActionResult(
            ok=False,
            method="dom",
            action="type",
            target=field_description,
            app="Chrome",
            details={"field_description": field_description, "value": value},
            retryable=True,
            confidence=0.2,
            error_message=f"DOM placeholder fill failed: {result}",
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="dom",
            action="type",
            target=field_description,
            app="Chrome",
            details={"field_description": field_description, "value": value},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_ax_click(button_name: str, app_name: Optional[str] = None) -> UIActionResult:
    """Try to click via macOS Accessibility API."""
    try:
        from accessibility import click_button
        app = app_name or _get_frontmost_app()
        if not app:
            return UIActionResult(
                ok=False,
                method="ax",
                action="click",
                target=button_name,
                retryable=True,
                confidence=0.0,
                error_message="No frontmost app for AX click",
            )
        result = click_button(app, button_name)
        if result:
            return UIActionResult(
                ok=True,
                method="ax",
                action="click",
                target=button_name,
                app=app,
                details={"button_name": button_name},
                confidence=0.90,
            )
        return UIActionResult(
            ok=False,
            method="ax",
            action="click",
            target=button_name,
            app=app,
            details={"button_name": button_name},
            retryable=True,
            confidence=0.4,
            error_message=f"AX click failed: button not found",
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="ax",
            action="click",
            target=button_name,
            app=app_name,
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_ax_fill(field_description: str, text: str, app_name: Optional[str] = None) -> UIActionResult:
    """Try to fill a field via macOS Accessibility API."""
    try:
        from accessibility import set_text_field_by_name
        app = app_name or _get_frontmost_app()
        if not app:
            return UIActionResult(
                ok=False,
                method="ax",
                action="type",
                target=field_description,
                retryable=True,
                confidence=0.0,
                error_message="No frontmost app for AX fill",
            )
        result = set_text_field_by_name(app, field_description, text)
        if result:
            return UIActionResult(
                ok=True,
                method="ax",
                action="type",
                target=field_description,
                app=app,
                details={"field_description": field_description, "text": text},
                confidence=0.90,
            )
        return UIActionResult(
            ok=False,
            method="ax",
            action="type",
            target=field_description,
            app=app,
            details={"field_description": field_description, "text": text},
            retryable=True,
            confidence=0.4,
            error_message=f"AX fill failed: field not found",
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="ax",
            action="type",
            target=field_description,
            app=app_name,
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_menu_click(target: str, app_name: Optional[str] = None, context: Optional[Dict[str, Any]] = None) -> UIActionResult:
    """Try to click a menu item via Accessibility using a menu path like 'File > Open'."""
    context = context or {}
    try:
        from accessibility import click_menu_item

        app = app_name or _get_frontmost_app()
        menu_name = context.get("menu_name")
        item_name = context.get("item_name")

        if not menu_name or not item_name:
            for sep in (">", "→", "/"):
                if sep in target:
                    parts = [p.strip() for p in target.split(sep, 1)]
                    if len(parts) == 2:
                        menu_name, item_name = parts
                        break

        if not app or not menu_name or not item_name:
            return UIActionResult(
                ok=False,
                method="ax",
                action="menu",
                target=target,
                app=app,
                retryable=True,
                confidence=0.0,
                error_message="Missing app, menu_name, or item_name for menu action",
            )

        result = click_menu_item(app, menu_name, item_name)
        if result:
            return UIActionResult(
                ok=True,
                method="ax",
                action="menu",
                target=target,
                app=app,
                details={"menu_name": menu_name, "item_name": item_name},
                confidence=0.9,
            )
        return UIActionResult(
            ok=False,
            method="ax",
            action="menu",
            target=target,
            app=app,
            details={"menu_name": menu_name, "item_name": item_name},
            retryable=True,
            confidence=0.2,
            error_message="AX menu click failed",
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="ax",
            action="menu",
            target=target,
            app=app_name,
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_ocr_click(description: str) -> UIActionResult:
    """Try to click by locating matching text via OCR (faster and more deterministic than vision)."""
    try:
        from capabilities.ocr import find_text_on_screen
        coords = find_text_on_screen(description)
        if coords:
            px, py = coords
            import pyautogui as pg
            pg.click(px, py)
            return UIActionResult(
                ok=True,
                method="ocr",
                action="click",
                target=description,
                confidence=0.82,
                details={"cx": px, "cy": py},
            )
        return UIActionResult(
            ok=False,
            method="ocr",
            action="click",
            target=description,
            retryable=True,
            confidence=0.0,
            error_message="Text not found via OCR",
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="ocr",
            action="click",
            target=description,
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_finder_navigate(path: str) -> UIActionResult:
    """Try to navigate to a folder path using the Finder adapter."""
    try:
        from capabilities.apps.finder_adapter import FinderAdapter
        result = FinderAdapter().navigate(path)
        if "opened" in result.lower() or "error" not in result.lower():
            return UIActionResult(
                ok=True,
                method="adapter",
                action="navigate",
                target=path,
                app="Finder",
                details={"path": path},
                confidence=0.95,
            )
        return UIActionResult(
            ok=False,
            method="adapter",
            action="navigate",
            target=path,
            app="Finder",
            details={"path": path},
            retryable=True,
            confidence=0.0,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="adapter",
            action="navigate",
            target=path,
            app="Finder",
            details={"path": path},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_finder_open_item(name: str) -> UIActionResult:
    """Try to open a file/folder by name using the Finder adapter."""
    try:
        from capabilities.apps.finder_adapter import FinderAdapter
        result = FinderAdapter().open_item(name)
        if "opened" in result.lower():
            return UIActionResult(
                ok=True,
                method="adapter",
                action="click",
                target=name,
                app="Finder",
                details={"name": name},
                confidence=0.92,
            )
        return UIActionResult(
            ok=False,
            method="adapter",
            action="click",
            target=name,
            app="Finder",
            details={"name": name},
            retryable=True,
            confidence=0.2,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="adapter",
            action="click",
            target=name,
            app="Finder",
            details={"name": name},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_settings_open_pane(pane_name: str) -> UIActionResult:
    """Try to open a System Settings pane using the Settings adapter."""
    try:
        from capabilities.apps.settings_adapter import SettingsAdapter
        result = SettingsAdapter().open_pane(pane_name)
        if "opened" in result.lower() or "error" not in result.lower():
            return UIActionResult(
                ok=True,
                method="adapter",
                action="navigate",
                target=pane_name,
                app="System Settings",
                details={"pane": pane_name},
                confidence=0.95,
            )
        return UIActionResult(
            ok=False,
            method="adapter",
            action="navigate",
            target=pane_name,
            app="System Settings",
            details={"pane": pane_name},
            retryable=True,
            confidence=0.0,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="adapter",
            action="navigate",
            target=pane_name,
            app="System Settings",
            details={"pane": pane_name},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_settings_toggle(label: str) -> UIActionResult:
    """Try to toggle a switch in System Settings using the Settings adapter."""
    try:
        from capabilities.apps.settings_adapter import SettingsAdapter
        result = SettingsAdapter().toggle_switch(label)
        if "toggled" in result.lower():
            return UIActionResult(
                ok=True,
                method="adapter",
                action="click",
                target=label,
                app="System Settings",
                details={"label": label},
                confidence=0.90,
            )
        return UIActionResult(
            ok=False,
            method="adapter",
            action="click",
            target=label,
            app="System Settings",
            details={"label": label},
            retryable=True,
            confidence=0.2,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="adapter",
            action="click",
            target=label,
            app="System Settings",
            details={"label": label},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_messages_open_conversation(contact: str) -> UIActionResult:
    """Try to open a Messages conversation using the Messages adapter."""
    try:
        from capabilities.apps.messages_adapter import MessagesAdapter
        adapter = MessagesAdapter()
        result = adapter.open_conversation(contact)
        if "opened" in result.lower():
            return UIActionResult(
                ok=True,
                method="adapter",
                action="navigate",
                target=contact,
                app="Messages",
                details={"contact": contact},
                confidence=0.90,
            )
        return UIActionResult(
            ok=False,
            method="adapter",
            action="navigate",
            target=contact,
            app="Messages",
            details={"contact": contact},
            retryable=True,
            confidence=0.2,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="adapter",
            action="navigate",
            target=contact,
            app="Messages",
            details={"contact": contact},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_messages_send_message(to: str, body: str) -> UIActionResult:
    """Try to send a message using the Messages adapter."""
    try:
        from capabilities.apps.messages_adapter import MessagesAdapter
        adapter = MessagesAdapter()
        result = adapter.send_message(to, body)
        if "sent" in result.lower():
            return UIActionResult(
                ok=True,
                method="adapter",
                action="type",
                target=to,
                app="Messages",
                details={"to": to, "body": body},
                confidence=0.90,
            )
        return UIActionResult(
            ok=False,
            method="adapter",
            action="type",
            target=to,
            app="Messages",
            details={"to": to, "body": body},
            retryable=True,
            confidence=0.2,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="adapter",
            action="type",
            target=to,
            app="Messages",
            details={"to": to, "body": body},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_mail_compose(to: str, subject: str, body: str) -> UIActionResult:
    """Try to compose an email using the Mail adapter."""
    try:
        from capabilities.apps.messages_adapter import MessagesAdapter
        adapter = MessagesAdapter("Mail")
        result = adapter.compose_mail(to, subject, body)
        if "composed" in result.lower():
            return UIActionResult(
                ok=True,
                method="adapter",
                action="navigate",
                target=to,
                app="Mail",
                details={"to": to, "subject": subject},
                confidence=0.90,
            )
        return UIActionResult(
            ok=False,
            method="adapter",
            action="navigate",
            target=to,
            app="Mail",
            details={"to": to, "subject": subject},
            retryable=True,
            confidence=0.2,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="adapter",
            action="navigate",
            target=to,
            app="Mail",
            details={"to": to, "subject": subject},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_docs_get_text() -> UIActionResult:
    """Try to get document text using the Docs adapter."""
    try:
        from capabilities.apps.docs_adapter import DocsAdapter
        app = _get_frontmost_app() or ""
        adapter = DocsAdapter(app)
        if "word" in app.lower():
            result = adapter.word_get_document_text()
            app_name = "Word"
        else:
            result = adapter.docs_get_document_text()
            app_name = "Google Docs"
        if "error" not in result.lower() and "no document" not in result.lower():
            return UIActionResult(
                ok=True,
                method="adapter",
                action="read",
                target="document",
                app=app_name,
                details={"text": result[:1000]},
                confidence=0.95,
            )
        return UIActionResult(
            ok=False,
            method="adapter",
            action="read",
            target="document",
            app=app_name,
            retryable=True,
            confidence=0.0,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="adapter",
            action="read",
            target="document",
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_vision_click(description: str) -> UIActionResult:
    """Try to click via vision-based coordinate detection (fallback)."""
    try:
        from capabilities.screen_control import find_and_click
        result = find_and_click(description)
        if "Clicked" in result or "clicked" in result:
            return UIActionResult(
                ok=True,
                method="vision",
                action="click",
                target=description,
                confidence=0.70,
            )
        return UIActionResult(
            ok=False,
            method="vision",
            action="click",
            target=description,
            retryable=True,
            confidence=0.2,
            error_message=f"Vision click failed: {result}",
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="vision",
            action="click",
            target=description,
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_scroll(direction: str, amount: int = 10) -> UIActionResult:
    """Try to scroll using the screen control primitive."""
    try:
        from capabilities.screen_control import scroll
        result = scroll(direction, amount)
        if "scroll failed" not in result.lower():
            return UIActionResult(
                ok=True,
                method="pointer",
                action="scroll",
                target=direction,
                details={"direction": direction, "amount": amount},
                confidence=0.88,
            )
        return UIActionResult(
            ok=False,
            method="pointer",
            action="scroll",
            target=direction,
            retryable=True,
            confidence=0.0,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="pointer",
            action="scroll",
            target=direction,
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_press_key(key: str, modifiers: Optional[List[str]] = None) -> UIActionResult:
    """Try to press a key or key combination."""
    try:
        if modifiers:
            from accessibility import press_key as ax_press_key
            ax_press_key(key, modifiers)
            return UIActionResult(
                ok=True,
                method="shortcut",
                action="press_key",
                target=key,
                details={"key": key, "modifiers": modifiers},
                confidence=0.9,
            )

        from capabilities.screen_control import press_key
        result = press_key(key)
        if "failed" not in result.lower():
            return UIActionResult(
                ok=True,
                method="shortcut",
                action="press_key",
                target=key,
                details={"key": key},
                confidence=0.9,
            )
        return UIActionResult(
            ok=False,
            method="shortcut",
            action="press_key",
            target=key,
            retryable=True,
            confidence=0.0,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="shortcut",
            action="press_key",
            target=key,
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_copy() -> UIActionResult:
    """Try to copy selected text using Command+C shortcut."""
    try:
        import pyautogui as pg
        pg.hotkey("command", "c")
        return UIActionResult(
            ok=True,
            method="shortcut",
            action="copy",
            target="selected text",
            confidence=0.95,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="shortcut",
            action="copy",
            target="selected text",
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_paste() -> UIActionResult:
    """Try to paste clipboard content using Command+V shortcut."""
    try:
        import pyautogui as pg
        pg.hotkey("command", "v")
        return UIActionResult(
            ok=True,
            method="shortcut",
            action="paste",
            target="clipboard",
            confidence=0.95,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="shortcut",
            action="paste",
            target="clipboard",
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_select_all() -> UIActionResult:
    """Try to select all text using Command+A shortcut."""
    try:
        import pyautogui as pg
        pg.hotkey("command", "a")
        return UIActionResult(
            ok=True,
            method="shortcut",
            action="select",
            target="all text",
            confidence=0.95,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="shortcut",
            action="select",
            target="all text",
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_verify(expected_outcome: str) -> UIActionResult:
    """Try to verify if an expected outcome occurred using the screen control primitive."""
    try:
        from capabilities.screen_control import verify_action
        result = verify_action(expected_outcome)
        return UIActionResult(
            ok=True,
            method="vision",
            action="verify",
            target=expected_outcome,
            details={"verification": result},
            confidence=0.85,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="vision",
            action="verify",
            target=expected_outcome,
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_drag(from_description: str, to_description: str) -> UIActionResult:
    """Try to drag from one element to another using the screen control primitive."""
    try:
        from capabilities.screen_control import drag_element
        result = drag_element(from_description, to_description)
        if "dragged" in result.lower():
            return UIActionResult(
                ok=True,
                method="vision",
                action="drag",
                target=f"{from_description} → {to_description}",
                details={"from": from_description, "to": to_description},
                confidence=0.75,
            )
        return UIActionResult(
            ok=False,
            method="vision",
            action="drag",
            target=f"{from_description} → {to_description}",
            details={"from": from_description, "to": to_description},
            retryable=True,
            confidence=0.0,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="vision",
            action="drag",
            target=f"{from_description} → {to_description}",
            details={"from": from_description, "to": to_description},
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def _try_dom_submit() -> UIActionResult:
    """Try to submit the active browser form."""
    try:
        from capabilities.apps.chrome_adapter import ChromeAdapter
        result = ChromeAdapter().submit_focused_form()
        if "submitted" in result.lower():
            return UIActionResult(
                ok=True,
                method="dom",
                action="submit",
                target="active form",
                app="Chrome",
                confidence=0.9,
            )
        return UIActionResult(
            ok=False,
            method="dom",
            action="submit",
            target="active form",
            app="Chrome",
            retryable=True,
            confidence=0.1,
            error_message=result,
        )
    except Exception as e:
        return UIActionResult(
            ok=False,
            method="dom",
            action="submit",
            target="active form",
            app="Chrome",
            retryable=True,
            confidence=0.0,
            error_message=str(e),
        )


def perform_ui_action(
    action: str,
    target: str,
    context: Optional[Dict[str, Any]] = None,
) -> UIActionResult:
    """
    Execute a UI action using the strategy ladder.

    Args:
        action: The type of action ("click", "type", "menu", "drag", "submit", "verify")
        target: Description of the target (button name, selector, field description, etc.)
        context: Optional context including:
            - app_name: specific app to target
            - selector: CSS selector for DOM methods
            - text: text to type for fill actions
            - value: value to fill (alias for text)

    Returns:
        UIActionResult with structured outcome information.
    """
    context = context or {}
    app_name = context.get("app_name")
    selector = context.get("selector")
    text = context.get("text") or context.get("value")

    # Strategy ladder
    results: List[UIActionResult] = []

    if action == "scroll":
        amount = int(context.get("amount", 10))
        direction = (context.get("direction") or target or "down").strip().lower()
        return _try_scroll(direction, amount)

    if action == "press_key":
        key = (context.get("key") or target or "enter").strip()
        modifiers = context.get("modifiers")
        return _try_press_key(key, modifiers)

    if action == "menu":
        return _try_menu_click(target, app_name, context)

    if action == "drag":
        from_desc = context.get("from") or context.get("from_description") or ""
        to_desc = context.get("to") or context.get("to_description") or target
        if from_desc and to_desc:
            return _try_drag(from_desc, to_desc)
        return UIActionResult(
            ok=False,
            method="none",
            action="drag",
            target=target,
            retryable=False,
            confidence=0.0,
            error_message="Drag requires 'from' and 'to' in context",
        )

    if action == "verify":
        return _try_verify(target)

    if action == "copy":
        return _try_copy()

    if action == "paste":
        return _try_paste()

    if action == "select":
        if target.lower() == "all" or target.lower() == "select all":
            return _try_select_all()
        # For specific text selection, would need more complex logic
        return UIActionResult(
            ok=False,
            method="none",
            action="select",
            target=target,
            retryable=False,
            confidence=0.0,
            error_message="Specific text selection not implemented yet. Use 'select all' or select via click+drag.",
        )

    if action == "submit":
        if _is_chrome_frontmost():
            result = _try_dom_submit()
            results.append(result)
            if result.ok:
                return result
        return _try_press_key("enter", context.get("modifiers"))

    # 1. Try app-specific adapters when frontmost
    # Finder: navigate to folders, open items
    if _is_finder_frontmost():
        if action == "navigate" or ("folder" in target.lower() or "/" in target):
            result = _try_finder_navigate(target)
            results.append(result)
            if result.ok:
                return result
        if action == "click":
            result = _try_finder_open_item(target)
            results.append(result)
            if result.ok:
                return result

    # System Settings: open panes, toggle switches
    if _is_settings_frontmost():
        if action == "navigate" or ("pane" in target.lower() or "settings" in target.lower()):
            result = _try_settings_open_pane(target)
            results.append(result)
            if result.ok:
                return result
        if action == "click":
            result = _try_settings_toggle(target)
            results.append(result)
            if result.ok:
                return result

    # Messages/Mail: open conversations, send messages, compose emails
    if _is_messages_frontmost():
        if action == "navigate" or ("conversation" in target.lower() or "contact" in target.lower()):
            result = _try_messages_open_conversation(target)
            results.append(result)
            if result.ok:
                return result
        if action == "type" and text:
            to = context.get("to") or target
            result = _try_messages_send_message(to, text)
            results.append(result)
            if result.ok:
                return result
        if action == "navigate" and ("compose" in target.lower() or "email" in target.lower()):
            to = context.get("to") or ""
            subject = context.get("subject") or ""
            body = text or ""
            if to:
                result = _try_mail_compose(to, subject, body)
                results.append(result)
                if result.ok:
                    return result

    # Word/Google Docs: read documents, type text, format
    if _is_docs_frontmost():
        if action == "read" or ("document" in target.lower() or "text" in target.lower()):
            result = _try_docs_get_text()
            results.append(result)
            if result.ok:
                return result
        # For type actions in docs, let them fall through to standard AX/type methods
        # since the docs adapter typing is similar to standard typing

    # 1b. Try DOM methods if in Chrome and selector is available
    if _is_chrome_frontmost() and selector:
        if action == "click":
            result = _try_dom_click(selector)
            results.append(result)
            if result.ok:
                return result
        elif action == "type" and text:
            result = _try_dom_fill(selector, text)
            results.append(result)
            if result.ok:
                return result

    # 1c. Try Chrome adapter text-based DOM actions when no selector is available
    if _is_chrome_frontmost() and not selector:
        if action == "click":
            result = _try_dom_click_text(target)
            results.append(result)
            if result.ok:
                return result
        elif action == "type" and text:
            result = _try_dom_fill_by_placeholder(target, text)
            results.append(result)
            if result.ok:
                return result

    # 2. Try AX methods for native apps
    if action == "click":
        result = _try_ax_click(target, app_name)
        results.append(result)
        if result.ok:
            return result
    elif action == "type" and text:
        result = _try_ax_fill(target, text, app_name)
        results.append(result)
        if result.ok:
            return result

    # 3. Try OCR/text anchoring — fast, no API call, works for any text-labeled element
    if action == "click":
        result = _try_ocr_click(target)
        results.append(result)
        if result.ok:
            return result

    # 4. Fallback to vision-based clicking (LLM coordinate guess)
    if action == "click":
        result = _try_vision_click(target)
        results.append(result)
        return result

    # If we get here, all methods failed
    return UIActionResult(
        ok=False,
        method="none",
        action=action,
        target=target,
        app=app_name,
        retryable=False,
        confidence=0.0,
        error_message="All strategies failed",
        details={"attempts": [r.error_message for r in results]},
    )
