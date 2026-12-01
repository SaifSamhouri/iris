"""
Vision bridge — safe wrapper for screenshot + vision analysis.

Only used as a fallback when DOM/text observations are insufficient.
"""

import io
import logging
from typing import Optional
from PIL import Image

logger = logging.getLogger("iris.autonomy.vision_bridge")


def analyze_screenshot(
    screenshot_bytes: bytes,
    prompt: str,
    model: str = "claude",
) -> Optional[str]:
    """
    Analyze a screenshot using vision LLM.
    
    Args:
        screenshot_bytes: Screenshot image bytes
        prompt: Analysis prompt
        model: Vision model to use (claude or groq)
    
    Returns:
        Vision analysis text or None
    """
    try:
        # Import existing vision capability
        from capabilities.screen import _analyze_with_claude, _analyze_with_groq
        
        # Compress screenshot to reduce cost
        compressed_bytes = _compress_screenshot(screenshot_bytes)
        
        if not compressed_bytes:
            logger.warning("Screenshot compression failed")
            return None
        
        # Try Claude first (better vision), fallback to Groq
        if model == "claude":
            result = _analyze_with_claude(compressed_bytes, prompt)
            if result:
                logger.info("Vision analysis complete (Claude, %d bytes)", len(compressed_bytes))
                return result
        
        # Fallback to Groq
        result = _analyze_with_groq(compressed_bytes, prompt)
        if result:
            logger.info("Vision analysis complete (Groq, %d bytes)", len(compressed_bytes))
            return result
        
        logger.warning("Vision analysis failed (both models)")
        return None
    
    except Exception as exc:
        logger.error("Vision analysis error: %s", exc)
        return None


def analyze_screen_for_task(
    prompt: str,
    use_existing_screenshot: bool = True,
) -> Optional[str]:
    """
    Analyze current screen for a task using existing screen awareness.
    
    Args:
        prompt: Analysis prompt
        use_existing_screenshot: Use existing screen capture (default True)
    
    Returns:
        Vision analysis text or None
    """
    try:
        from capabilities.screen import screen_awareness
        
        result = screen_awareness(prompt, auto_context=use_existing_screenshot)
        
        if result:
            logger.info("Screen analysis complete")
            return result
        
        return None
    
    except Exception as exc:
        logger.error("Screen analysis error: %s", exc)
        return None


def _compress_screenshot(screenshot_bytes: bytes, max_size: int = 1024, quality: int = 85) -> Optional[bytes]:
    """
    Compress screenshot to reduce vision API costs.
    
    Args:
        screenshot_bytes: Original screenshot bytes
        max_size: Maximum dimension (width or height)
        quality: JPEG quality (1-100)
    
    Returns:
        Compressed image bytes or None
    """
    try:
        # Open image
        img = Image.open(io.BytesIO(screenshot_bytes))
        
        # Convert to RGB if needed
        if img.mode != "RGB":
            img = img.convert("RGB")
        
        # Resize if too large
        width, height = img.size
        if width > max_size or height > max_size:
            if width > height:
                new_width = max_size
                new_height = int(height * (max_size / width))
            else:
                new_height = max_size
                new_width = int(width * (max_size / height))
            
            img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
            logger.debug("Resized screenshot: %dx%d → %dx%d", width, height, new_width, new_height)
        
        # Compress to JPEG
        output = io.BytesIO()
        img.save(output, format="JPEG", quality=quality, optimize=True)
        compressed_bytes = output.getvalue()
        
        compression_ratio = len(compressed_bytes) / len(screenshot_bytes)
        logger.debug(
            "Compressed screenshot: %d → %d bytes (%.1f%%)",
            len(screenshot_bytes),
            len(compressed_bytes),
            compression_ratio * 100,
        )
        
        return compressed_bytes
    
    except Exception as exc:
        logger.error("Screenshot compression failed: %s", exc)
        return None


def should_use_vision(
    has_dom: bool,
    has_text: bool,
    error_suspected: bool = False,
    blocked_suspected: bool = False,
) -> bool:
    """
    Determine if vision analysis should be used.
    
    Vision is only used when:
    - No DOM structure available
    - No text content available
    - Error or blocked state suspected
    
    Args:
        has_dom: Whether DOM structure is available
        has_text: Whether text content is available
        error_suspected: Whether an error is suspected
        blocked_suspected: Whether a blocked state is suspected
    
    Returns:
        True if vision should be used, False otherwise
    """
    # If we have both DOM and text, vision not needed
    if has_dom and has_text:
        return False
    
    # If we have neither, vision needed
    if not has_dom and not has_text:
        return True
    
    # If error or blocked, vision helpful
    if error_suspected or blocked_suspected:
        return True
    
    # Default: don't use vision
    return False
