"""
Shared mute state backed by a JSON file so that the server.py process
(FastAPI/uvicorn) and the main.py process (listen/speak loop) both read
and write the same ground truth.

Cross-process problem: each Python process has its own copy of module
globals, so setting _mic_muted in server.py has no effect on the flag
in main.py. Writing to a small file (< 1 µs overhead) solves this.
"""

import json
import os

_MUTE_FILE = os.path.expanduser("~/.iris/mute.json")


def _ensure_dir() -> None:
    os.makedirs(os.path.dirname(_MUTE_FILE), exist_ok=True)


def read_mute_state() -> dict:
    try:
        with open(_MUTE_FILE) as f:
            return json.load(f)
    except Exception:
        return {"mic": False, "voice": False}


def _write_mute_state(mic: bool, voice: bool) -> None:
    _ensure_dir()
    try:
        with open(_MUTE_FILE, "w") as f:
            json.dump({"mic": mic, "voice": voice}, f)
    except Exception:
        pass


def is_mic_muted() -> bool:
    return read_mute_state().get("mic", False)


def is_voice_muted() -> bool:
    return read_mute_state().get("voice", False)


def set_mic_muted(muted: bool) -> None:
    state = read_mute_state()
    _write_mute_state(bool(muted), state.get("voice", False))


def set_voice_muted(muted: bool) -> None:
    state = read_mute_state()
    _write_mute_state(state.get("mic", False), bool(muted))
