"""
Observer — builds structured observation objects for autonomous tasks.

Prioritizes cheap observations (DOM, visible text) over expensive vision calls.
Vision is used only as a fallback when structure is insufficient.
"""

import logging
import time
from typing import Any, Dict, Optional
from enum import Enum

logger = logging.getLogger("iris.autonomy.observer")


class SurfaceType(Enum):
    """Type of surface being observed."""
    BROWSER = "browser"
    NATIVE_APP = "native_app"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class ObservationQuality(Enum):
    """Quality/completeness of observation data."""
    RICH = "rich"  # DOM + text + forms available
    BASIC = "basic"  # Only text/URL available
    VISION_ENHANCED = "vision_enhanced"  # Includes vision analysis
    POOR = "poor"  # Minimal data


class Observation:
    """
    Structured observation of current task state.
    
    Contains multiple layers of observation data, from cheap (DOM) to
    expensive (vision), with quality indicators.
    """
    
    def __init__(
        self,
        surface_type: SurfaceType,
        timestamp: Optional[float] = None,
    ):
        self.surface_type = surface_type
        self.timestamp = timestamp or time.time()
        
        # Basic state (always available)
        self.app: Optional[str] = None
        self.window_title: Optional[str] = None
        self.url: Optional[str] = None
        
        # Browser DOM state (cheap, preferred)
        self.browser_dom_summary: Optional[Dict[str, Any]] = None
        self.browser_visible_text: Optional[str] = None
        self.forms: Optional[list] = None
        self.clickables: Optional[list] = None
        self.interactive_elements: Optional[list] = None
        
        # Native UI state (cheap)
        self.ax_summary: Optional[str] = None
        self.ocr_text: Optional[str] = None
        
        # Vision state (expensive, fallback only)
        self.vision_summary: Optional[str] = None
        self.screenshot_path: Optional[str] = None
        
        # Derived flags
        self.sensitive_regions_present: bool = False
        self.error_detected: bool = False
        self.blocked_state: Optional[str] = None
        
        # Quality indicator
        self.quality: ObservationQuality = ObservationQuality.POOR
    
    def has_structure(self) -> bool:
        """Check if observation has structured data (DOM or AX)."""
        return bool(
            self.browser_dom_summary
            or self.forms
            or self.clickables
            or self.ax_summary
        )
    
    def has_text(self) -> bool:
        """Check if observation has text content."""
        return bool(
            self.browser_visible_text
            or self.ocr_text
        )
    
    def needs_vision(self) -> bool:
        """
        Determine if vision analysis is needed.
        
        Vision is only needed when:
        - No structured data available (no DOM, no AX)
        - No text content available
        - Error or blocked state suspected
        """
        if self.vision_summary:
            return False  # Already have vision
        
        # If we have structure and text, vision not needed
        if self.has_structure() and self.has_text():
            return False
        
        # If we have no structure and no text, need vision
        if not self.has_structure() and not self.has_text():
            return True
        
        # If error suspected, might need vision
        if self.error_detected or self.blocked_state:
            return True
        
        return False
    
    def to_summary(self, include_vision: bool = True) -> str:
        """
        Generate a compact text summary for LLM context.
        
        Args:
            include_vision: Whether to include vision summary
        
        Returns:
            Formatted observation summary
        """
        lines = []
        
        # Basic state
        if self.url:
            lines.append(f"URL: {self.url}")
        elif self.app:
            lines.append(f"App: {self.app}")
            if self.window_title:
                lines.append(f"Window: {self.window_title}")
        
        # Structured data (preferred)
        if self.forms:
            form_count = len(self.forms)
            lines.append(f"Forms: {form_count} detected")
            for i, form in enumerate(self.forms[:2]):  # First 2 forms
                inputs = form.get("inputs", [])
                input_names = [inp.get("name") or inp.get("placeholder") for inp in inputs[:3]]
                lines.append(f"  Form {i+1}: {', '.join(filter(None, input_names))}")
        
        if self.interactive_elements:
            lines.append("Interactive elements (choose by index):")
            for el in self.interactive_elements[:30]:
                idx = el.get("idx")
                etype = el.get("type")
                label = el.get("text") or el.get("name") or ""
                selector = el.get("selector") or ""
                if selector:
                    lines.append(f"  [{idx}] {etype}: {label}  selector={selector}")
                else:
                    lines.append(f"  [{idx}] {etype}: {label}  (no selector — use element_index={idx})")
        elif self.clickables:
            button_count = sum(1 for c in self.clickables if c.get("type") == "button")
            link_count = sum(1 for c in self.clickables if c.get("type") == "link")
            if button_count:
                lines.append(f"Buttons: {button_count}")
            if link_count:
                lines.append(f"Links: {link_count}")
        
        # Text content (cheap fallback)
        if self.browser_visible_text:
            text_preview = self.browser_visible_text[:200].replace("\n", " ")
            lines.append(f"Visible text: {text_preview}...")
        elif self.ocr_text:
            text_preview = self.ocr_text[:200].replace("\n", " ")
            lines.append(f"OCR text: {text_preview}...")
        
        # Vision (expensive fallback)
        if include_vision and self.vision_summary:
            lines.append(f"Vision: {self.vision_summary}")
        
        # Flags
        if self.blocked_state:
            lines.append(f"⚠️ Blocked: {self.blocked_state}")
        
        if self.error_detected:
            lines.append("⚠️ Error detected on page")
        
        return "\n".join(lines)
    
    def to_dict(self) -> Dict[str, Any]:
        """Serialize observation to dict."""
        return {
            "surface_type": self.surface_type.value,
            "timestamp": self.timestamp,
            "app": self.app,
            "window_title": self.window_title,
            "url": self.url,
            "browser_dom_summary": self.browser_dom_summary,
            "browser_visible_text": self.browser_visible_text[:500] if self.browser_visible_text else None,
            "forms": self.forms,
            "clickables": self.clickables[:20] if self.clickables else None,
            "ax_summary": self.ax_summary,
            "ocr_text": self.ocr_text[:500] if self.ocr_text else None,
            "vision_summary": self.vision_summary,
            "screenshot_path": self.screenshot_path,
            "sensitive_regions_present": self.sensitive_regions_present,
            "error_detected": self.error_detected,
            "blocked_state": self.blocked_state,
            "quality": self.quality.value,
        }


def observe_browser_state(
    browser_executor,
    use_vision: bool = False,
) -> Observation:
    """
    Observe current browser state using Playwright.
    
    Args:
        browser_executor: BrowserExecutor instance
        use_vision: Force vision analysis (default False)
    
    Returns:
        Observation object
    """
    obs = Observation(surface_type=SurfaceType.BROWSER)
    
    try:
        # Get cheap structured state first
        state = browser_executor.get_state()
        
        obs.url = state.get("url")
        obs.window_title = state.get("title")
        obs.browser_visible_text = state.get("visible_text", "")[:2000]
        obs.forms = state.get("forms", [])
        obs.clickables = state.get("clickables", [])
        obs.interactive_elements = state.get("interactive_elements") or []
        obs.browser_dom_summary = {
            "form_count": len(obs.forms),
            "clickable_count": len(obs.clickables),
        }
        
        # Check for errors or blocked states in visible text
        if obs.browser_visible_text:
            text_lower = obs.browser_visible_text.lower()
            
            # Error detection
            if any(err in text_lower for err in ["error", "failed", "not found", "404", "500"]):
                obs.error_detected = True
            
            # Blocked state detection
            from autonomy.task_policy import should_pause_for_blocked_state
            obs.blocked_state = should_pause_for_blocked_state(obs.browser_visible_text)
        
        # Determine quality
        if obs.has_structure() and obs.has_text():
            obs.quality = ObservationQuality.RICH
        elif obs.has_text():
            obs.quality = ObservationQuality.BASIC
        
        # Only use vision if explicitly requested or needed
        if use_vision or obs.needs_vision():
            logger.info("Using vision analysis (structure insufficient)")
            vision_result = _add_vision_analysis(obs, browser_executor)
            if vision_result:
                obs.quality = ObservationQuality.VISION_ENHANCED
        else:
            logger.debug("Skipping vision (DOM + text sufficient)")
        
        return obs
    
    except Exception as exc:
        logger.error("Failed to observe browser state: %s", exc)
        obs.quality = ObservationQuality.POOR
        return obs


def observe_native_app_state(
    app_name: str,
    use_vision: bool = False,
) -> Observation:
    """
    Observe current native app state using Accessibility API.
    
    Args:
        app_name: Application name
        use_vision: Force vision analysis (default False)
    
    Returns:
        Observation object
    """
    obs = Observation(surface_type=SurfaceType.NATIVE_APP)
    obs.app = app_name
    
    try:
        from screen_state_context import get_screen_state
        
        # Get basic screen state
        state = get_screen_state()
        obs.window_title = state.window_title
        
        # Try to get AX summary (cheap)
        try:
            from accessibility import read_ui_text
            ax_result = read_ui_text()
            if ax_result.get("ok"):
                obs.ax_summary = ax_result.get("result", "")[:1000]
        except Exception:
            pass
        
        # Determine quality
        if obs.ax_summary:
            obs.quality = ObservationQuality.BASIC
        
        # Only use vision if needed
        if use_vision or obs.needs_vision():
            logger.info("Using vision analysis for native app")
            _add_vision_analysis_native(obs)
            if obs.vision_summary:
                obs.quality = ObservationQuality.VISION_ENHANCED
        else:
            logger.debug("Skipping vision (AX data sufficient)")
        
        return obs
    
    except Exception as exc:
        logger.error("Failed to observe native app state: %s", exc)
        obs.quality = ObservationQuality.POOR
        return obs


def _add_vision_analysis(obs: Observation, browser_executor) -> bool:
    """
    Add vision analysis to browser observation.
    
    Returns True if vision was added, False otherwise.
    """
    try:
        from autonomy.vision_bridge import analyze_screenshot
        
        # Take screenshot
        screenshot_bytes = browser_executor.screenshot()
        if not screenshot_bytes:
            return False
        
        # Analyze with vision
        prompt = "Describe what you see on this webpage. Focus on interactive elements, forms, errors, and the main content."
        vision_result = analyze_screenshot(screenshot_bytes, prompt)
        
        if vision_result:
            obs.vision_summary = vision_result
            return True
        
        return False
    
    except Exception as exc:
        logger.warning("Vision analysis failed: %s", exc)
        return False


def _add_vision_analysis_native(obs: Observation) -> bool:
    """
    Add vision analysis to native app observation.
    
    Returns True if vision was added, False otherwise.
    """
    try:
        from capabilities.screen import screen_awareness
        
        # Use existing screen awareness
        prompt = f"Describe what you see in {obs.app}. Focus on UI elements, buttons, text fields, and any errors or dialogs."
        vision_result = screen_awareness(prompt, auto_context=False)
        
        if vision_result:
            obs.vision_summary = vision_result
            return True
        
        return False
    
    except Exception as exc:
        logger.warning("Vision analysis failed: %s", exc)
        return False
