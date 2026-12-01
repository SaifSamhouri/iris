import threading
import sounddevice as sd
import numpy as np
import wave
import tempfile
import os
import time
import warnings
import whisper
import webrtcvad
import collections
from voice import is_iris_speaking
from mute_state import is_mic_muted, set_mic_muted  # cross-process shared state

# Set this to make the current record_until_silence call return immediately
_yield_mic = threading.Event()


def yield_mic():
    """Signal the wake-word listener to release the mic so a follow-up can listen."""
    _yield_mic.set()

warnings.filterwarnings("ignore")

print("[Iris loading voice recognition...]")
whisper_model = whisper.load_model("small")
print("[Voice recognition ready]")

WAKE_WORDS = ["hey iris", "iris"]
DEVICE_SAMPLE_RATE = 96000
TARGET_SAMPLE_RATE = 16000
CHANNELS = 1
FRAME_DURATION = 30
FRAME_SIZE = int(TARGET_SAMPLE_RATE * FRAME_DURATION / 1000)

vad = webrtcvad.Vad(2)  # 2 = more aggressive, less likely to mistake background noise for speech

def get_input_device():
    try:
        device_info = sd.query_devices(kind='input')
        print(f"[Mic: {device_info['name']} @ {int(device_info['default_samplerate'])}Hz]")
        return device_info['index']
    except Exception as e:
        print(f"[Mic auto-detect failed: {e}]")
        return None

def resample(audio_np, orig_rate, target_rate):
    if orig_rate == target_rate:
        return audio_np
    ratio = target_rate / orig_rate
    target_len = int(len(audio_np) * ratio)
    indices = np.linspace(0, len(audio_np) - 1, target_len)
    return np.interp(indices, np.arange(len(audio_np)), audio_np).astype(np.int16)

def record_until_silence(max_wait=None):
    """
    Record until speech ends. If max_wait is set (seconds), return None
    if no speech starts within that time window.
    """
    print("[Listening...]")

    while is_iris_speaking():
        time.sleep(0.1)

    time.sleep(1.2)  # wait for speaker audio to fully clear before opening mic

    ring_buffer = collections.deque(maxlen=70)
    triggered = False
    voiced_frames = []
    silent_chunks = 0
    wait_start = time.time()
    record_start = time.time()
    MAX_RECORD_SECONDS = 20

    device = get_input_device()
    native_frame_size = int(DEVICE_SAMPLE_RATE * FRAME_DURATION / 1000)

    _yield_mic.clear()

    with sd.RawInputStream(
        samplerate=DEVICE_SAMPLE_RATE,
        channels=CHANNELS,
        dtype='int16',
        blocksize=native_frame_size,
        device=device
    ) as stream:
        while True:
            if _yield_mic.is_set():
                return None  # release the mic for follow-up listen

            if is_mic_muted():
                return None  # mic muted mid-recording — drop everything captured so far

            raw_frame, _ = stream.read(native_frame_size)

            if is_iris_speaking():
                wait_start = time.time()  # reset timer while Iris speaks
                continue

            # Timeout: no speech started within max_wait seconds
            if max_wait and not triggered and (time.time() - wait_start) > max_wait:
                return None

            # Hard cap: never record more than MAX_RECORD_SECONDS — prevents getting stuck
            if triggered and (time.time() - record_start) > MAX_RECORD_SECONDS:
                break

            np_frame = np.frombuffer(bytes(raw_frame), dtype=np.int16)
            resampled = resample(np_frame, DEVICE_SAMPLE_RATE, TARGET_SAMPLE_RATE)
            vad_frame = resampled.tobytes()

            if len(resampled) != FRAME_SIZE:
                continue

            is_speech = vad.is_speech(vad_frame, TARGET_SAMPLE_RATE)

            if not triggered:
                ring_buffer.append((raw_frame, is_speech))
                num_voiced = len([f for f, s in ring_buffer if s])
                if num_voiced > 0.5 * ring_buffer.maxlen:
                    triggered = True
                    wait_start = time.time()  # speech started, reset for safety
                    voiced_frames.extend([f for f, s in ring_buffer])
                    ring_buffer.clear()
            else:
                voiced_frames.append(raw_frame)
                ring_buffer.append((raw_frame, is_speech))
                num_unvoiced = len([f for f, s in ring_buffer if not s])
                if num_unvoiced > 0.92 * ring_buffer.maxlen:
                    silent_chunks += 1
                    if silent_chunks >= 7:
                        break
                else:
                    silent_chunks = 0

    all_raw = b''.join([bytes(f) for f in voiced_frames])
    np_audio = np.frombuffer(all_raw, dtype=np.int16)
    resampled_audio = resample(np_audio, DEVICE_SAMPLE_RATE, TARGET_SAMPLE_RATE)
    return resampled_audio.tobytes()

def save_audio(audio_bytes):
    fd, temp_file = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    with wave.open(temp_file, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(TARGET_SAMPLE_RATE)
        wf.writeframes(audio_bytes)
    return temp_file

def _is_mostly_latin(text: str) -> bool:
    """Return True if the text is predominantly Latin-script characters."""
    if not text:
        return False
    latin = sum(1 for c in text if c.isalpha() and ord(c) < 0x0250)
    total = sum(1 for c in text if c.isalpha())
    return total == 0 or (latin / total) >= 0.8


def transcribe(audio_file):
    result = whisper_model.transcribe(
        audio_file,
        language="en",
        initial_prompt=(
            "Hey Iris, open, close, play, pause, skip, stop, yes, no, okay, got it, "
            "set a timer, remind me, send a message, what time is it, battery, calendar, "
            "search for, find files, take a screenshot, turn on do not disturb, "
            "scroll down, click on, log me into, open YouTube, open Spotify, "
            "what's the weather, morning briefing, set volume, dim the lights, "
            "find recent files, open my resume, delete, create a folder"
        ),
    )
    os.remove(audio_file)

    # Calculate confidence metrics
    segments = result.get("segments", [])
    avg_no_speech = 0.0
    avg_logprob = 0.0
    if segments:
        avg_no_speech = sum(s.get("no_speech_prob", 0) for s in segments) / len(segments)
        avg_logprob = sum(s.get("avg_logprob", 0) for s in segments) / len(segments)

    # Discard if Whisper itself isn't confident there was real speech
    if segments:
        if avg_no_speech > 0.45:
            return "", {"avg_no_speech": avg_no_speech, "avg_logprob": avg_logprob, "rejected": True, "reason": "no_speech"}
        if avg_logprob < -1.0:
            return "", {"avg_no_speech": avg_no_speech, "avg_logprob": avg_logprob, "rejected": True, "reason": "logprob"}

    text = result["text"].strip().lower()
    if not _is_mostly_latin(text):
        return "", {"avg_no_speech": avg_no_speech, "avg_logprob": avg_logprob, "rejected": True, "reason": "not_latin"}

    confidence = {
        "avg_no_speech": avg_no_speech,
        "avg_logprob": avg_logprob,
        "rejected": False,
    }
    return text, confidence

def listen_for_wake_word():
    if is_mic_muted():
        return False, None
    audio_bytes = record_until_silence()
    if not audio_bytes:
        return False, None
    temp_file = save_audio(audio_bytes)
    text, confidence = transcribe(temp_file)
    print(f"[Heard: {text}] [confidence: no_speech={confidence.get('avg_no_speech', 0):.2f} logprob={confidence.get('avg_logprob', 0):.2f}]")

    # Skip wake word detection if confidence is too low (stricter than general transcription)
    if confidence.get("avg_no_speech", 0) > 0.35 or confidence.get("avg_logprob", 0) < -0.8:
        return False, None

    for wake_word in WAKE_WORDS:
        if wake_word in text:
            after_wake = text.split(wake_word, 1)[-1].strip().lstrip('., ')
            if after_wake and len(after_wake.split()) >= 2:
                return True, after_wake
            return True, None

    return False, None

def listen_for_command(max_wait=None):
    if is_mic_muted():
        return None
    audio_bytes = record_until_silence(max_wait=max_wait)
    if not audio_bytes:
        return None
    temp_file = save_audio(audio_bytes)
    text, confidence = transcribe(temp_file)
    print(f"[You said: {text}] [confidence: no_speech={confidence.get('avg_no_speech', 0):.2f} logprob={confidence.get('avg_logprob', 0):.2f}]")
    return text if text else None
