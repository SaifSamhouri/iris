import os
import time
import random
import threading
import logging
import requests
from brain import chat, chat_stream
from daily_context import startup_load
from ears import listen_for_wake_word, listen_for_command
from voice import speak, stop_speaking, is_iris_speaking, set_speak_rate
from active_awareness import followup_queue
from proactive import start_proactive, startup_greeting
from session_tracker import start_tracking
from task_manager import TASK_MANAGER
from active_awareness import start_active_awareness
from logging_utils import configure_logging
from dotenv import load_dotenv

load_dotenv()

configure_logging()
logger = logging.getLogger("iris.main")

GOODBYE_WORDS = ["goodbye iris", "go to sleep iris", "sleep iris", "bye iris"]
SHUTDOWN_WORDS = ["shut down", "go offline"]

def update_iris_state(state):
    try:
        requests.post("http://localhost:8000/state", json={"state": state})
    except:
        pass

def update_iris_transcript(text):
    try:
        requests.post("http://localhost:8000/transcript", json={"text": text}, timeout=1)
    except:
        pass

def listen_for_interrupt():
    """
    Runs in background while Iris is speaking.
    Stops her if the user speaks above a threshold — no Whisper needed.
    Uses a simple energy check so it's instant and doesn't fight the speaker audio.
    """
    import sounddevice as sd
    import numpy as np

    SAMPLE_RATE = 16000
    CHUNK = 1024
    # Threshold: user voice is typically 1500-5000 RMS; speaker bleed is lower
    THRESHOLD = 1200
    # Require 3 consecutive loud chunks to avoid false triggers from speaker bleed
    CONSECUTIVE_REQUIRED = 3
    consecutive = 0

    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype='int16', blocksize=CHUNK) as stream:
            while is_iris_speaking():
                data, _ = stream.read(CHUNK)
                rms = np.sqrt(np.mean(np.frombuffer(data, dtype=np.int16).astype(np.float32) ** 2))
                if rms > THRESHOLD:
                    consecutive += 1
                    if consecutive >= CONSECUTIVE_REQUIRED:
                        if is_iris_speaking():
                            logger.info("Interrupt detected — stopping Iris")
                            stop_speaking()
                            return True
                else:
                    consecutive = 0
    except Exception as e:
        logger.warning("Interrupt listener error: %s", e)
    return False

_VOICE_CORRECTIONS = {
    "the lines ": "the lions ",
    "the line ": "the lion ",
    "detroit lines": "detroit lions",
    "detroit line ": "detroit lions ",
    " lines ": " lions ",
    " lines.": " lions.",
    " lines?": " lions?",
    "d&d": "dnd",
    "d & d": "dnd",
    "and a mute": "unmute",
    "on mute": "unmute",
    "un mute": "unmute",
    "a mute": "unmute",
    "freak s you": "freak su",
    "freak sue": "freak su",
    "freaks you": "freak su",
    "free guess you": "freak su",
    "free gas you": "freak su",
    "freak s u ": "freak su ",
    "log me into game": "log me into gmail",
    "log in to game": "log into gmail",
    "open my result": "open my resume",
    "open my resume": "open my resume",
    "do not disturb": "do not disturb",
    "don't disturb": "do not disturb",
    "take a screen shot": "take a screenshot",
    "screen shot": "screenshot",
    "find recent pdf": "find recent pdf",
    "set a reminder": "remind me",
}

def _correct_speech(text):
    """Fix common Whisper mishearings before sending to brain."""
    t = text
    for wrong, right in _VOICE_CORRECTIONS.items():
        t = t.replace(wrong, right)
    return t

_THINKING_PHRASES = [
    "One moment.",
    "Give me a second.",
    "On it.",
    "Checking now.",
    "Looking into it.",
]

_THINKING_DELAY = float(os.getenv("IRIS_THINKING_DELAY", "1.0"))

_command_active = threading.Event()  # True while Iris is processing + speaking a command

def listen_for_interrupt_stream():
    """
    Stays alive for the entire duration of a streamed command (processing + speaking).
    Stops speech if user voice detected above threshold.
    """
    import sounddevice as sd
    import numpy as np

    SAMPLE_RATE = 16000
    CHUNK = 1024
    THRESHOLD = 1200
    CONSECUTIVE_REQUIRED = 3
    consecutive = 0

    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype='int16', blocksize=CHUNK) as stream:
            while _command_active.is_set():
                data, _ = stream.read(CHUNK)
                rms = np.sqrt(np.mean(np.frombuffer(data, dtype=np.int16).astype(np.float32) ** 2))
                if rms > THRESHOLD:
                    consecutive += 1
                    if consecutive >= CONSECUTIVE_REQUIRED and is_iris_speaking():
                        logger.info("Interrupt detected — stopping Iris")
                        stop_speaking()
                        consecutive = 0
                else:
                    consecutive = 0
    except Exception as e:
        logger.warning("Interrupt listener error: %s", e)

def handle_command(command):
    """Process one command through brain and speak the response sentence by sentence."""
    command = _correct_speech(command)
    update_iris_state("thinking")
    _command_active.set()

    # If first sentence takes more than 2.5s, say a thinking phrase
    said_phrase = False
    phrase_done = True

    def _maybe_say_thinking():
        nonlocal said_phrase, phrase_done
        time.sleep(_THINKING_DELAY)
        if not said_phrase:
            said_phrase = True
            phrase_done = False
            speak(random.choice(_THINKING_PHRASES))
            phrase_done = True

    thinking_timer = threading.Thread(target=_maybe_say_thinking, daemon=True)
    thinking_timer.start()

    # Single interrupt thread — stays alive across all sentences
    interrupt_thread = threading.Thread(target=listen_for_interrupt_stream, daemon=True)
    interrupt_thread.start()

    printed_lines = []

    try:
        for sentence in chat_stream(command):
            if not sentence or not sentence.strip():
                continue

            # Cancel thinking phrase on first sentence arrival
            said_phrase = True
            while not phrase_done:
                time.sleep(0.05)

            update_iris_state("responding")
            print(f"[Iris] {sentence}", flush=True)
            printed_lines.append(sentence)
            speak(sentence)
            update_iris_transcript(sentence)

        if printed_lines:
            logger.info("Iris response complete")

    except Exception as e:
        logger.exception("Chat error")
        said_phrase = True
        error_msg = "Something went wrong on my end. Try again."
        update_iris_state("responding")
        speak(error_msg)
    finally:
        _command_active.clear()
        interrupt_thread.join(timeout=1)

    update_iris_state("idle")

def main():
    logger.info("Iris is online.")
    logger.info("Say 'Hey Iris' or 'Iris' to start a conversation.")
    startup_load()
    start_tracking()
    start_proactive()
    start_active_awareness(_command_active)
    threading.Thread(target=startup_greeting, daemon=True).start()

    while True:
        try:
            update_iris_state("idle")
            detected, inline_command = listen_for_wake_word()

            # Proactive follow-up: Iris asked a question and yielded the mic
            if not detected:
                try:
                    issue_ctx = followup_queue.get_nowait()
                    logger.info("Follow-up listen triggered for: %s", issue_ctx)
                    update_iris_state("listening")
                    reply = listen_for_command(max_wait=8)
                    if reply:
                        reply_lower = reply.strip().lower()
                        print(f"[You] {reply}", flush=True)
                        _NO_WORDS = ["no", "nope", "never mind", "nevermind", "don't", "nah"]
                        if any(w in reply_lower for w in _NO_WORDS):
                            speak("Got it.")
                        else:
                            # Yes or any other affirmative — hand off with context
                            handle_command(f"{reply} — context: {issue_ctx}")
                    update_iris_state("idle")
                except Exception:
                    pass
                continue

            logger.info("Iris active — say 'Goodbye Iris' to end conversation")
            update_iris_state("listening")

            # Command spoken inline with wake word (e.g. "Hey Iris what time is it")
            if inline_command and len(inline_command.strip()) > 2:
                inline_command = _correct_speech(inline_command)
                print(f"[You] {inline_command}", flush=True)
                if any(word in inline_command.lower() for word in SHUTDOWN_WORDS):
                    speak("Going offline.")
                    TASK_MANAGER.stop_all()
                    return
                handle_command(inline_command)

            # Conversation loop — times out after 45s of silence
            CONVO_TIMEOUT = 45
            while True:
                update_iris_state("listening")
                command = listen_for_command(max_wait=CONVO_TIMEOUT)

                # Timed out — no speech detected, return to wake word
                if command is None:
                    logger.info("Conversation timed out — returning to wake word")
                    update_iris_state("idle")
                    break

                if len(command.strip()) < 2:
                    continue

                print(f"[You] {command}", flush=True)

                if any(word in command.lower() for word in GOODBYE_WORDS):
                    update_iris_state("idle")
                    speak("Talk later, sir.")
                    break

                if any(word in command.lower() for word in SHUTDOWN_WORDS):
                    speak("Going offline.")
                    TASK_MANAGER.stop_all()
                    return

                handle_command(command)

        except KeyboardInterrupt:
            logger.info("Iris: Going offline.")
            TASK_MANAGER.stop_all()
            break
        except Exception as e:
            logger.exception("Main loop error")
            speak("Hit an error. Give me a second.")
            continue

if __name__ == "__main__":
    main()
