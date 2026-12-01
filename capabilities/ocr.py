"""
OCR module — text extraction and text anchoring via macOS Vision framework.

Provides:
  - extract_text_with_locations() — full-screen OCR → [{text, x, y, w, h, cx, cy, confidence}]
  - find_text_on_screen(query)    — locate text and return center (x, y) or None
  - screen_text_summary()         — flat text dump of all visible text for LLM context
"""

import logging
import os
import subprocess
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger("iris.ocr")

try:
    import Vision
    import Foundation
    _VISION_AVAILABLE = True
except ImportError:
    _VISION_AVAILABLE = False
    logger.debug("pyobjc Vision not available; OCR disabled")

_SCREEN_PNG = "/tmp/iris_ocr_screen.png"
_SCREEN_JPG = "/tmp/iris_ocr_screen.jpg"


# ── Screen capture helpers ────────────────────────────────────────────────────

def _capture_and_size() -> Tuple[Optional[str], int, int]:
    """
    Capture the screen, compress to JPEG for speed, and return
    (image_path, logical_width, logical_height).
    Returns (None, 0, 0) on failure.
    """
    try:
        subprocess.run(["screencapture", "-x", _SCREEN_PNG], check=True, capture_output=True)
        use_path = _SCREEN_PNG
        sips = subprocess.run(
            ["sips", "-Z", "1920", "-s", "format", "jpeg", "-s", "formatOptions", "85",
             _SCREEN_PNG, "--out", _SCREEN_JPG],
            capture_output=True,
        )
        if sips.returncode == 0 and os.path.getsize(_SCREEN_JPG) > 0:
            use_path = _SCREEN_JPG

        from capabilities.screen_control import _logical_size
        w, h = _logical_size()
        return use_path, w, h
    except Exception as exc:
        logger.warning("OCR screen capture failed: %s", exc)
        return None, 0, 0


def _cleanup():
    for p in (_SCREEN_PNG, _SCREEN_JPG):
        try:
            os.remove(p)
        except Exception:
            pass


# ── Vision framework OCR ──────────────────────────────────────────────────────

def _run_vision_ocr(image_path: str, screen_w: int, screen_h: int) -> List[Dict]:
    """
    Run macOS Vision VNRecognizeTextRequest on image_path.

    Vision bounding boxes are normalized (0–1) with origin at *bottom-left*.
    We flip the Y axis to produce top-left-origin screen pixels.
    """
    if not _VISION_AVAILABLE:
        return []
    try:
        url = Foundation.NSURL.fileURLWithPath_(image_path)
        handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(url, {})

        request = Vision.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
        request.setUsesLanguageCorrection_(True)

        success, err = handler.performRequests_error_([request], None)
        if not success:
            logger.debug("Vision OCR request failed: %s", err)
            return []

        results = []
        for obs in (request.results() or []):
            candidates = obs.topCandidates_(1)
            if not candidates:
                continue
            text = candidates[0].string()
            confidence = float(candidates[0].confidence())
            bbox = obs.boundingBox()

            # Convert Vision normalized coords (bottom-left origin) → pixel coords (top-left origin)
            x = int(bbox.origin.x * screen_w)
            y = int((1.0 - bbox.origin.y - bbox.size.height) * screen_h)
            w = int(bbox.size.width * screen_w)
            h = int(bbox.size.height * screen_h)
            cx = x + w // 2
            cy = y + h // 2

            results.append({
                "text": text,
                "x": x, "y": y, "w": w, "h": h,
                "cx": cx, "cy": cy,
                "confidence": confidence,
            })
        return results
    except Exception as exc:
        logger.warning("Vision OCR error: %s", exc)
        return []


# ── Public API ────────────────────────────────────────────────────────────────

def extract_text_with_locations() -> List[Dict]:
    """
    Extract all visible text from the screen with bounding boxes.

    Returns a list of dicts:
      {text, x, y, w, h, cx, cy, confidence}
    where cx/cy are center coordinates in logical screen pixels.

    Returns an empty list if OCR is unavailable or the screen cannot be captured.
    """
    if not _VISION_AVAILABLE:
        return []
    path, sw, sh = _capture_and_size()
    if not path:
        return []
    try:
        return _run_vision_ocr(path, sw, sh)
    finally:
        _cleanup()


def find_text_on_screen(query: str, fuzzy: bool = True) -> Optional[Tuple[int, int]]:
    """
    Find a text string on screen and return its center (cx, cy) in logical pixels.

    Strategy:
      1. Exact case-insensitive substring match.
      2. If fuzzy=True, fall back to word-overlap partial match.

    Returns None if not found or OCR is unavailable.
    """
    items = extract_text_with_locations()
    if not items:
        return None

    query_lower = query.lower().strip()

    # Pass 1 — exact substring match
    for item in items:
        if query_lower in item["text"].lower():
            logger.debug("OCR found %r at (%d, %d)", query, item["cx"], item["cy"])
            return item["cx"], item["cy"]

    # Pass 2 — word overlap (fuzzy)
    if fuzzy:
        query_words = set(query_lower.split())
        best_score = 0
        best_item = None
        for item in items:
            text_words = set(item["text"].lower().split())
            overlap = len(query_words & text_words)
            if overlap > best_score:
                best_score = overlap
                best_item = item
        if best_item and best_score > 0:
            logger.debug(
                "OCR fuzzy-matched %r → %r at (%d, %d)",
                query, best_item["text"], best_item["cx"], best_item["cy"],
            )
            return best_item["cx"], best_item["cy"]

    return None


def screen_text_summary() -> str:
    """
    Return all visible text on screen as a flat newline-joined string.
    Useful for feeding into the LLM state-observation context.
    Returns empty string if OCR is unavailable.
    """
    items = extract_text_with_locations()
    texts = [item["text"] for item in items if item["text"].strip()]
    return "\n".join(texts)
