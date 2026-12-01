"""
Active Awareness System — makes Iris continuously aware of screen events without being asked.
4-layer architecture inspired by Jarvis: event-driven, local-first, selective cloud escalation.
"""

import queue
import threading
import time
import logging
import subprocess
import os
from dataclasses import dataclass, field
from typing import Optional, Dict, List
from datetime import datetime
import hashlib

# When Iris asks a proactive question, main.py reads from this queue to do the follow-up listen
followup_queue: queue.Queue = queue.Queue()

ACTIVE_AWARENESS_ENABLED = True

logger = logging.getLogger("iris.awareness")

# ── Keywords for local OCR detection ─────────────────────────────────────────
ERROR_KEYWORDS = [
    "error", "exception", "traceback", "failed", "fatal", "crash",
    "undefined", "null pointer", "segfault", "404", "500", "502",
    "npm err", "syntaxerror", "typeerror", "importerror", "keyerror"
]
WARNING_KEYWORDS = ["warning", "deprecated", "warn", "caution"]

# ── Meeting app names ─────────────────────────────────────────────────────────
MEETING_APPS = ["zoom", "teams", "google meet", "meet", "webex"]

# ── Writing apps for idle/stuck detection ───────────────────────────────────────
WRITING_APPS = ["word", "pages", "notes", "textedit", "google docs", "pages"]

# ── Session state ────────────────────────────────────────────────────────────
@dataclass
class _SessionState:
    current_app: str = ""
    app_start_time: float = 0.0
    last_spoken_time: float = 0.0
    last_command_time: float = 0.0
    last_error_description: str = ""
    meeting_active: bool = False
    errors_logged: List[Dict] = field(default_factory=list)
    last_claude_call: Dict[str, float] = field(default_factory=dict)
    last_screenshot_time: float = 0.0

_session = _SessionState()

# ── Perceptual hash cache per app ───────────────────────────────────────────────
_hash_cache: Dict[str, str] = {}

# ── Cooldowns ───────────────────────────────────────────────────────────────────
SCREENSHOT_COOLDOWN = 8.0  # seconds
CLAUDE_COOLDOWN = 60.0  # seconds
INTERRUPT_COOLDOWN = 90.0  # seconds
COMMAND_COOLDOWN = 30.0  # seconds

# ── Thread-safe locks ─────────────────────────────────────────────────────────
_session_lock = threading.Lock()
_hash_lock = threading.Lock()
_screenshot_lock = threading.Lock()

# ── External references (passed from main.py to avoid circular imports) ───────────
_command_active = None  # threading.Event
_is_iris_speaking = None  # callable

def _set_external_references(command_active_event, is_speaking_func):
    """Set external references from main.py."""
    global _command_active, _is_iris_speaking
    _command_active = command_active_event
    _is_iris_speaking = is_speaking_func


# ── Layer 1: macOS Accessibility Event Listener ───────────────────────────────
def _setup_accessibility_observer():
    """NSWorkspace observers require a running NSRunLoop on the calling thread.
    Background threads don't have one, so notifications silently drop.
    Always use polling instead — reliable from any thread."""
    return False


def _poll_app_switch():
    """Fallback polling for app switches if accessibility observer fails."""
    last_app = ""
    while ACTIVE_AWARENESS_ENABLED:
        try:
            from capabilities.screen import get_frontmost_app
            current_app = get_frontmost_app()
            if current_app and current_app != last_app:
                _handle_app_switch(current_app)
                last_app = current_app
        except Exception as e:
            logger.debug("App switch polling error: %s", e)
        time.sleep(2.0)


def _handle_app_switch(app_name: str):
    """Handle app switch event."""
    with _session_lock:
        if _session.current_app != app_name:
            _session.current_app = app_name
            _session.app_start_time = time.time()
            
            # Check if it's a meeting app
            app_lower = app_name.lower()
            _session.meeting_active = any(meet in app_lower for meet in MEETING_APPS)
            
            logger.info("App switch: %s (meeting: %s)", app_name, _session.meeting_active)
            threading.Thread(
                target=_process_event,
                args=({"app_name": app_name},),
                daemon=True,
            ).start()


# ── Layer 2: Local Pattern Recognition ─────────────────────────────────────────
def _get_app_window_id(app_name: str) -> Optional[int]:
    """Return the CGWindowID of the frontmost window for app_name, or None."""
    try:
        import Quartz
        windows = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID,
        )
        app_lower = app_name.lower()
        for w in windows:
            owner = (w.get("kCGWindowOwnerName") or "").lower()
            layer = w.get("kCGWindowLayer", 99)
            if app_lower in owner and layer == 0:
                return w.get("kCGWindowNumber")
    except Exception as e:
        logger.debug("Window ID lookup failed: %s", e)
    return None


def _capture_region(app_name: str) -> Optional[str]:
    """Capture the target app's window by ID so Iris overlay never bleeds in."""
    with _screenshot_lock:
        now = time.time()
        if now - _session.last_screenshot_time < SCREENSHOT_COOLDOWN:
            return None
        _session.last_screenshot_time = now

    import tempfile

    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)

    window_id = _get_app_window_id(app_name)
    if window_id is not None:
        # Capture exactly this window — overlapping windows (Iris overlay) are excluded
        ret = subprocess.run(
            ["screencapture", "-l", str(window_id), "-x", path],
            capture_output=True, timeout=5,
        )
        if ret.returncode == 0 and os.path.getsize(path) > 0:
            logger.debug("Captured window %d for %s", window_id, app_name)
            return path

    # Fallback: region capture using osascript bounds (less reliable)
    logger.debug("Window ID capture failed for %s — falling back to region", app_name)
    try:
        script = (
            f'tell application "System Events" to tell process "{app_name}" '
            f'to get bounds of front window'
        )
        result = subprocess.run(
            ["osascript", "-e", script], capture_output=True, text=True, timeout=3
        )
        if result.returncode == 0 and result.stdout.strip():
            raw = result.stdout.strip().replace(", ", ",").replace(" ", ",")
            left, top, right, bottom = map(int, raw.split(","))
            x, y, w, h = left, top, right - left, bottom - top
        else:
            x, y, w, h = 0, 0, 1920, 1080

        app_lower = app_name.lower()
        if any(term in app_lower for term in ["terminal", "iterm", "console"]):
            skip = int(h * 0.4)
            y += skip
            h -= skip
        elif any(b in app_lower for b in ["chrome", "safari", "firefox"]):
            skip = int(h * 0.12)
            y += skip
            h = int(h * 0.75)

        if w > 0 and h > 0:
            subprocess.run(
                ["screencapture", "-R", f"{x},{y},{w},{h}", "-x", path],
                capture_output=True, timeout=5,
            )
            return path
    except Exception as e:
        logger.debug("Region capture error: %s", e)
    return None


def _ocr_region(image_path: str) -> Optional[str]:
    """Extract text from image using macOS Vision framework via file URL."""
    try:
        from Foundation import NSURL
        from Vision import VNRecognizeTextRequest, VNImageRequestHandler

        url = NSURL.fileURLWithPath_(image_path)
        request = VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(1)  # 1 = accurate
        request.setUsesLanguageCorrection_(True)

        handler = VNImageRequestHandler.alloc().initWithURL_options_(url, {})
        success, error = handler.performRequests_error_([request], None)

        if not success:
            logger.info("OCR Vision error: %s", error)
            return None

        results = request.results()
        if not results:
            return None

        text_parts = [r.topCandidates_(1)[0].string() for r in results if r.topCandidates_(1)]
        return "\n".join(text_parts) or None

    except ImportError:
        logger.warning("pyobjc Vision not available — skipping OCR")
        return None
    except Exception as e:
        logger.info("OCR error: %s", e)
        return None


def _check_keywords(text: str) -> bool:
    """Check if text contains error or warning keywords."""
    if not text:
        return False
    text_lower = text.lower()
    return any(kw in text_lower for kw in ERROR_KEYWORDS)


def _perceptual_hash_diff(image_path: str, app_name: str) -> bool:
    """Check if image has meaningfully changed using perceptual hash."""
    try:
        from PIL import Image
        import imagehash
        
        img = Image.open(image_path)
        current_hash = str(imagehash.phash(img))
        
        with _hash_lock:
            last_hash = _hash_cache.get(app_name)
            if last_hash is None:
                _hash_cache[app_name] = current_hash
                return True  # First time, process it
            
            # Hamming distance
            diff = sum(c1 != c2 for c1, c2 in zip(last_hash, current_hash))
            if diff < 10:  # Below threshold, hasn't meaningfully changed
                return False
            
            _hash_cache[app_name] = current_hash
            return True
    except ImportError:
        logger.warning("imagehash not available — skipping hash diff")
        return True  # Process anyway if hash check unavailable
    except Exception as e:
        logger.debug("Hash diff error: %s", e)
        return True  # Process anyway on error


def _layer2_check(app_name: str) -> Optional[Dict]:
    """Layer 2: Local pattern recognition."""
    image_path = _capture_region(app_name)
    if not image_path:
        return None

    # Check B: Perceptual hash diff
    if not _perceptual_hash_diff(image_path, app_name):
        logger.info("Layer 2: screen unchanged for %s — skipping", app_name)
        try: os.remove(image_path)
        except: pass
        return None

    # Check A: Keyword OCR
    text = _ocr_region(image_path)
    if not text:
        logger.info("Layer 2: OCR returned nothing for %s", app_name)
        try: os.remove(image_path)
        except: pass
        return None

    logger.info("Layer 2: OCR text sample for %s: %s", app_name, text[:120].replace('\n', ' '))

    if not _check_keywords(text):
        logger.info("Layer 2: no error keywords in %s", app_name)
        try: os.remove(image_path)
        except: pass
        return None

    logger.info("Layer 2: FLAGGED error keywords in %s", app_name)
    # Reset hash so next poll re-evaluates even if screen looks the same
    with _hash_lock:
        _hash_cache.pop(app_name, None)
    # Note: image_path is NOT deleted here — Layer 3 needs it
    return {
        "image_path": image_path,
        "ocr_text": text,
        "app_name": app_name,
    }


# ── Layer 3: Claude Vision Escalation ─────────────────────────────────────────
def _layer3_escalate(data: Dict) -> Optional[str]:
    """Layer 3: Claude vision escalation for intelligent interrupt decision."""
    now = time.time()
    app = data["app_name"]
    last_call = _session.last_claude_call.get(app, 0.0)
    if now - last_call < CLAUDE_COOLDOWN:
        logger.info("Layer 3: Claude cooldown active for %s — skipping", app)
        return None

    logger.info("Layer 3: escalating to Claude for %s", app)
    try:
        from capabilities.screen import _claude_vision
        import base64

        if not os.path.exists(data["image_path"]):
            logger.info("Layer 3: image file missing — skipping")
            return None

        with open(data["image_path"], "rb") as f:
            image_data = base64.b64encode(f.read()).decode("utf-8")
        
        with _session_lock:
            minutes_in_app = int((time.time() - _session.app_start_time) / 60) if _session.app_start_time > 0 else 0
            session_context = f"User has been in {data['app_name']} for {minutes_in_app} minutes"
        
        ocr_snippet = data["ocr_text"][:200] if len(data["ocr_text"]) > 200 else data["ocr_text"]
        
        prompt = f"""You are Iris, a proactive AI assistant watching the user's screen.

Context:
- App: {data['app_name']}
- Time in app: {minutes_in_app} minutes
- OCR snippet: {ocr_snippet}

Look at this screen and answer:
1. ISSUE: (one sentence — what error or problem is visible?)
2. INTERRUPT: YES or NO

Say YES if: a real error, exception, or crash is visible that the user likely didn't intend (e.g. FileNotFoundError, ImportError, SyntaxError, build failure, crash log).
Say NO if: the error was clearly intentional (e.g. `raise ValueError("test")`), it's just a warning, or there's no real problem.

Format your response exactly as:
ISSUE: <one sentence description>
INTERRUPT: YES or NO"""

        response = _claude_vision(image_data, "image/png", prompt, "")
        _session.last_claude_call[app] = time.time()
        logger.info("Layer 3: Claude response: %s", response[:300])

        # Parse structured response
        issue_line = ""
        interrupt_yes = False
        for line in response.splitlines():
            line = line.strip()
            if line.upper().startswith("ISSUE:"):
                issue_line = line[6:].strip()
            elif line.upper().startswith("INTERRUPT:"):
                interrupt_yes = "yes" in line.lower()

        if interrupt_yes:
            return issue_line or "An error appeared on screen"
        else:
            logger.info("Layer 3: Claude said NO — not interrupting")
            return None
    except Exception as e:
        logger.warning("Layer 3: Claude vision escalation failed: %s", e)
        return None


# ── Layer 4: Context Tracking + Interrupt Decision ───────────────────────────
def _string_similarity(s1: str, s2: str) -> float:
    """Simple string similarity check (ratio of common words)."""
    if not s1 or not s2:
        return 0.0
    words1 = set(s1.lower().split())
    words2 = set(s2.lower().split())
    if not words1 or not words2:
        return 0.0
    intersection = words1.intersection(words2)
    return len(intersection) / max(len(words1), len(words2))


def _should_interrupt(issue_description: str) -> bool:
    """Decide whether to interrupt based on session state and rules."""
    now = time.time()
    
    # Check if external references are set
    if _is_iris_speaking is None or _command_active is None:
        logger.warning("External references not set for interrupt decision")
        return False
    
    # Rule 1: Never interrupt while Iris is speaking
    if _is_iris_speaking():
        logger.info("Skipping interrupt: Iris is speaking")
        return False

    # Rule 2: Never interrupt during active command
    if _command_active.is_set():
        logger.info("Skipping interrupt: Command active")
        return False

    # Rule 3: Cooldown since last proactive interruption
    if now - _session.last_spoken_time < INTERRUPT_COOLDOWN:
        logger.info("Skipping interrupt: Proactive cooldown (%.0fs remaining)", INTERRUPT_COOLDOWN - (now - _session.last_spoken_time))
        return False

    # Rule 4: Don't repeat similar error
    similarity = _string_similarity(issue_description, _session.last_error_description)
    if similarity > 0.7:
        logger.info("Skipping interrupt: Similar to last error (%.2f)", similarity)
        return False

    # Rule 5: Never interrupt during meetings
    if _session.meeting_active:
        logger.info("Skipping interrupt: Meeting active")
        return False

    # Rule 6: Cooldown since last user command
    if now - _session.last_command_time < COMMAND_COOLDOWN:
        logger.info("Skipping interrupt: Recent user command (%.0fs remaining)", COMMAND_COOLDOWN - (now - _session.last_command_time))
        return False
    
    return True


def _speak_interrupt(issue_description: str):
    """Speak the interrupt message. If it ends with a question, queue a follow-up listen."""
    try:
        from voice import speak_text, is_iris_speaking
        message = f"Heads up — {issue_description}. Want me to take a look?"
        logger.info("Speaking interrupt: %s", message)
        speak_text(message)

        with _session_lock:
            _session.last_spoken_time = time.time()
            _session.last_error_description = issue_description

        # Message is a question — yield the mic so main.py can listen for the reply
        if message.rstrip().endswith("?"):
            # Wait for speech to finish before yielding mic
            while is_iris_speaking():
                time.sleep(0.05)
            time.sleep(0.3)  # tiny gap so mic doesn't pick up speaker tail
            from ears import yield_mic
            yield_mic()
            followup_queue.put(issue_description)
            logger.info("Follow-up listen queued for: %s", issue_description)
    except Exception as e:
        logger.warning("Failed to speak interrupt: %s", e)


def _log_error(data: Dict, issue_description: str, spoken: bool):
    """Log error to session for later queries."""
    with _session_lock:
        _session.errors_logged.append({
            "timestamp": datetime.now().isoformat(),
            "app": data["app_name"],
            "ocr_text": data["ocr_text"][:100],
            "issue_description": issue_description,
            "spoken": spoken,
        })


# ── Main event loop ─────────────────────────────────────────────────────────
def _process_event(event_data: Dict):
    """Process an event through all 4 layers."""
    if not ACTIVE_AWARENESS_ENABLED:
        return
    
    app_name = event_data.get("app_name", "")
    if not app_name:
        return
    
    # Layer 2: Local pattern recognition
    layer2_result = _layer2_check(app_name)
    if not layer2_result:
        return
    
    logger.info("Layer 2 flagged potential error in %s", app_name)
    
    # Layer 3: Claude vision escalation
    issue_description = _layer3_escalate(layer2_result)
    try: os.remove(layer2_result.get("image_path", ""))
    except: pass

    if not issue_description:
        _log_error(layer2_result, "Flagged but Claude said NO", False)
        return

    logger.info("Layer 3 confirmed: %s", issue_description)

    # Layer 4: Interrupt decision
    if _should_interrupt(issue_description):
        _speak_interrupt(issue_description)
        _log_error(layer2_result, issue_description, True)
    else:
        _log_error(layer2_result, issue_description, False)


# ── Idle + stuck detection ────────────────────────────────────────────────────
_last_idle_check = 0.0
_last_idle_trigger = 0.0

def _check_idle_stuck():
    """Check if user is stuck in a writing app and offer help."""
    global _last_idle_check, _last_idle_trigger
    now = time.time()
    
    if now - _last_idle_check < 300:  # Check every 5 minutes
        return
    _last_idle_check = now
    
    if now - _last_idle_trigger < 1200:  # Max once per 20 minutes
        return
    
    with _session_lock:
        app_lower = _session.current_app.lower()
        is_writing_app = any(writing in app_lower for writing in WRITING_APPS)
        idle_time = now - _session.last_command_time
        
        if is_writing_app and idle_time > 600:  # 10+ minutes idle in writing app
            # Would need Claude to decide if they look stuck — for now, skip
            # This is a placeholder for future enhancement
            pass


# ── Background loop ───────────────────────────────────────────────────────────
def _run_loop(stop_event):
    """Main background loop for active awareness."""
    # Try to setup accessibility observer
    observer_active = _setup_accessibility_observer()
    
    if not observer_active:
        # Fallback to polling
        threading.Thread(target=_poll_app_switch, daemon=True).start()
    
    while not stop_event.is_set():
        _check_idle_stuck()
        with _session_lock:
            current_app = _session.current_app
        if current_app:
            threading.Thread(
                target=_process_event,
                args=({"app_name": current_app},),
                daemon=True,
            ).start()
        stop_event.wait(15.0)


# ── Public API ───────────────────────────────────────────────────────────────
def start_active_awareness(command_active_event):
    """Start the active awareness system."""
    global _command_active
    _command_active = command_active_event
    
    # Import is_iris_speaking from voice.py
    try:
        from voice import is_iris_speaking as _is_speaking
        _set_external_references(command_active_event, _is_speaking)
    except ImportError:
        logger.warning("Could not import is_iris_speaking from voice.py")
    
    if not ACTIVE_AWARENESS_ENABLED:
        logger.info("Active awareness disabled via flag")
        return
    
    # Check for Screen Recording and Accessibility permissions
    try:
        result = subprocess.run(
            ["osascript", "-e", 'tell application "System Events" to get name of first process whose frontmost is true'],
            capture_output=True, text=True, timeout=3
        )
        if result.returncode != 0:
            logger.warning("Accessibility permissions may not be granted. Please check System Settings.")
    except Exception as e:
        logger.warning("Could not verify accessibility permissions: %s", e)
    
    logger.info("Starting active awareness system")
    from task_manager import TASK_MANAGER
    TASK_MANAGER.start_loop("active_awareness", _run_loop)


def stop_active_awareness():
    """Stop the active awareness system."""
    from task_manager import TASK_MANAGER
    TASK_MANAGER.stop_task("active_awareness")
    logger.info("Active awareness stopped")


def get_errors_logged():
    """Return logged errors for 'what happened' queries."""
    with _session_lock:
        return _session.errors_logged.copy()


def update_last_command_time():
    """Update last command time (call when user speaks to Iris)."""
    with _session_lock:
        _session.last_command_time = time.time()
