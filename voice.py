import subprocess
import re
import time
import threading
from mute_state import is_voice_muted, set_voice_muted  # cross-process shared state

is_speaking = False
_speak_process = None
_interrupt_requested = False
_speak_rate = 200  # words per minute — macOS default is ~175, Ava sounds good at 200

# Global lock — only one speech process runs at a time.
# Proactive alerts and main responses queue naturally; no overlapping audio.
_speak_lock = threading.Lock()

RATE_KEYWORDS = {
    "faster": 240, "fast": 240, "quicker": 240, "speed up": 240,
    "slower": 160, "slow": 160, "slow down": 160, "slower please": 160,
    "normal": 200, "default": 200, "regular speed": 200,
}

RATE_CONTEXT_REQUIRED = ["talk", "speak", "speed", "voice", "rate"]

def set_speak_rate(user_message):
    global _speak_rate
    msg = user_message.lower()
    # Must have a speed-related context word to avoid intercepting light/other commands
    if not any(ctx in msg for ctx in RATE_CONTEXT_REQUIRED):
        return None
    for kw, rate in RATE_KEYWORDS.items():
        if kw in msg:
            _speak_rate = rate
            return f"Got it, speaking at {'faster' if rate > 200 else 'slower' if rate < 200 else 'normal'} speed now."
    return None

def clean_for_speech(text):
    # Remove code blocks entirely
    text = re.sub(r'```[\s\S]*?```', 'See the terminal for the code.', text)
    # Remove markdown bold/italic
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    text = re.sub(r'\*(.*?)\*', r'\1', text)
    # Remove backtick inline code
    text = re.sub(r'`(.*?)`', r'\1', text)
    # Remove markdown headers
    text = re.sub(r'#{1,6}\s', '', text)
    # Remove bullet points and dashes
    text = re.sub(r'^\s*[-–•]\s', '', text, flags=re.MULTILINE)
    # Phonetic fix — keep in case name appears anywhere
    text = re.sub(r'\bSaif\b', 'Safe', text)
    text = re.sub(r'\bsaif\b', 'Safe', text)
    # Acronyms — force letter-by-letter pronunciation
    text = re.sub(r'\bMSU\b', 'M. S. U.', text)
    text = re.sub(r'\bNFL\b', 'N. F. L.', text)
    text = re.sub(r'\bNBA\b', 'N. B. A.', text)
    text = re.sub(r'\bDND\b', 'D. N. D.', text)
    text = re.sub(r'\bFreak\s*S\.?\s*U\.?\b', 'Freak S. U.', text, flags=re.IGNORECASE)
    # Strip URLs entirely rather than reading them out
    text = re.sub(r'https?://\S+', '', text)
    # Remove trailing em-dashes that sound awkward spoken
    text = re.sub(r'\s*—\s*$', '.', text, flags=re.MULTILINE)
    return text.strip()

def split_sentences(text):
    """Split text into speakable sentences."""
    parts = re.split(r'(?<=[.!?])\s+', text)
    return [p.strip() for p in parts if p.strip()]

def speak(text):
    """Speak the full text. Sentence-by-sentence so interrupt can happen between them."""
    global is_speaking, _speak_process, _interrupt_requested

    if is_voice_muted():
        return

    cleaned = clean_for_speech(text)
    if not cleaned:
        return

    with _speak_lock:
        _interrupt_requested = False
        is_speaking = True

        try:
            sentences = split_sentences(cleaned)
            if not sentences:
                sentences = [cleaned]

            for sentence in sentences:
                if _interrupt_requested or is_voice_muted():
                    break
                _speak_process = subprocess.Popen(["say", "-v", "Ava", "-r", str(_speak_rate), sentence])
                _speak_process.wait()
                _speak_process = None

        except Exception as e:
            print(f"[Voice error: {e}]")
        finally:
            _speak_process = None
            _interrupt_requested = False
            time.sleep(0.3)
            is_speaking = False

def speak_text(text):
    """Speak a single piece of text — used by proactive alerts and timers.
    Waits for any current speech to finish before starting (no overlapping audio)."""
    global is_speaking, _speak_process

    if is_voice_muted():
        return

    cleaned = clean_for_speech(text)
    if not cleaned:
        return
    with _speak_lock:
        is_speaking = True
        try:
            _speak_process = subprocess.Popen(["say", "-v", "Ava", "-r", str(_speak_rate), cleaned])
            _speak_process.wait()
        except Exception as e:
            print(f"[Voice error: {e}]")
        finally:
            _speak_process = None
            time.sleep(0.2)
            is_speaking = False

def stop_speaking():
    """Interrupt Iris mid-sentence."""
    global _speak_process, is_speaking, _interrupt_requested
    _interrupt_requested = True
    if _speak_process and _speak_process.poll() is None:
        _speak_process.terminate()
        _speak_process = None
    is_speaking = False

def is_iris_speaking():
    return is_speaking
