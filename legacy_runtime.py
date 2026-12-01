import logging
import re
import threading
import time

from daily_context import record_conversation
from accessibility import accessibility_action
from agent_loop import is_agent_request, run_agent
from briefing import generate_briefing, is_briefing_request
from calendar_control import calendar_action
from context_builder import build_context, needs_memory
from discord_integration import discord_action
from google_integration import google_action
from homekit_control import homekit_action
from intent_classifier import _keyword_fallback, _sanitize_modules, classify_intent
from integrations import contacts_action, notes_action, reminders_action
from linkedin_integration import linkedin_action
from llm_client import _stream_with_fallback, call_deepseek, call_with_fallback
from mac_control import mac_action
from memory import add_rule, retrieve_memory, save_memory
from microsoft_integration import microsoft_action
from oauth_manager import oauth_action
from personality import IRIS_PERSONALITY, route
from response_cache import check_fast_path, llm_cache_get, llm_cache_set
from search import extract_weather_location, search, should_search
from session_tracker import answer_session_query
from system_control import (
    SCREEN_AUTO_TRIGGERS,
    browser_action,
    dnd_action,
    email_action,
    execution_action,
    file_search_action,
    git_action,
    imessage_action,
    pomodoro_action,
    screen_action,
    system_action,
    timer_action,
)
from voice import set_speak_rate

logger = logging.getLogger("iris.legacy_runtime")

RULE_TRIGGERS = [
    "stop mentioning", "don't mention", "never mention",
    "always remember", "remember that", "don't ever",
    "never say", "stop saying", "i told you to",
    "don't bring up", "stop bringing up",
]

_MESSAGE_SIGNALS = [
    "text", "imessage", "message", "messages",
    "texted", "hit bro", "hit mom", "hit dad", "hit my",
    "shoot bro", "shoot mom", "shoot him", "shoot her",
    "send bro", "send mom", "send dad", "send him", "send her", "send them", "send my",
    "send a message", "send a text", "send something", "send an",
    "reply saying", "reply with", "just reply", "respond with", "send back",
    "said to me", "said in", "saying in", "what did bro", "what did mom",
    "what did my", "last thing bro", "last thing mom", "last thing my",
    "catch me up", "group chat", "group text", "breakdown",
    "mandem", "326", "freaks", "freak su", "gym bros", "roll roll",
    "what were they", "what was going on in", "whats going on in",
]

_MESSAGE_EXCLUSIONS = [
    "calendar", "reminder", "remind me", "schedule", "appointment",
    "weather", "search", "google", "youtube", "timer", "alarm",
    "battery", "volume", "brightness", "wifi", "bluetooth",
]

_SENTENCE_SPLIT_RE = re.compile(r'(?<=[.!?])\s+')


def _compose_user_prompt(user_message, context):
    context = (context or "").strip()
    if not context:
        return user_message
    return f"{context}\n\nUSER REQUEST: {user_message}"


def build_messages(user_message, context, conversation_history):
    messages = [{"role": "system", "content": IRIS_PERSONALITY}]
    messages.extend(conversation_history[-30:])
    messages.append({"role": "user", "content": _compose_user_prompt(user_message, context)})
    return messages


def finalize_chat(user_message, full_response, conversation_history):
    save_memory(user_message, full_response)
    record_conversation(user_message, full_response, [])
    conversation_history.append({"role": "user", "content": user_message})
    conversation_history.append({"role": "assistant", "content": full_response})


def _append_history(user_message, response, conversation_history):
    conversation_history.append({"role": "user", "content": user_message})
    conversation_history.append({"role": "assistant", "content": response})


def _split_sentences(text):
    return [part.strip() for part in _SENTENCE_SPLIT_RE.split(text or "") if part.strip()]


def _get_relevant_memories(user_message):
    if not needs_memory(user_message):
        return ""
    result = {"memories": ""}

    def _retrieve():
        result["memories"] = retrieve_memory(user_message)

    worker = threading.Thread(target=_retrieve, daemon=True)
    worker.start()
    worker.join()
    return result["memories"]


def _resolve_modules(user_message):
    lower_message = user_message.lower()
    results = {"modules": None, "memories": ""}

    def _classify():
        results["modules"] = classify_intent(user_message)

    def _retrieve():
        results["memories"] = _get_relevant_memories(user_message)

    classifier = threading.Thread(target=_classify, daemon=True)
    memory = threading.Thread(target=_retrieve, daemon=True)
    classifier.start()
    memory.start()
    classifier.join()
    memory.join()

    modules = results["modules"] if results["modules"] is not None else _keyword_fallback(lower_message)
    return _sanitize_modules(modules, lower_message), results["memories"]


def _should_handle_messages(user_message):
    lower_message = user_message.lower()
    return any(signal in lower_message for signal in _MESSAGE_SIGNALS) and not any(
        exclusion in lower_message for exclusion in _MESSAGE_EXCLUSIONS
    )


def _timed(label, fn, *args):
    started = time.time()
    result = fn(*args)
    elapsed = time.time() - started
    if elapsed > 0.5:
        logger.warning("SLOW %s: %.2fs", label, elapsed)
    return result


def _add_context(context, label, value):
    if not value:
        return context
    return context + f"\n\n{label}: {value}"


def _prepare_context(user_message, active_modules, relevant_memories):
    context = build_context(user_message, relevant_memories)
    is_group_chat_request = False
    imessage_result = None

    if _should_handle_messages(user_message):
        imessage_result = imessage_action(user_message)
        if imessage_result:
            if "GROUP CHAT" in imessage_result:
                is_group_chat_request = True
            else:
                return context, imessage_result

    if should_search(user_message) and not is_group_chat_request:
        search_query = user_message
        if any(word in user_message.lower() for word in ["weather", "temperature", "forecast", "rain", "snow", "cold", "hot"]):
            search_query = user_message + f" {extract_weather_location(user_message)}"
        search_results = search(search_query, user_message=user_message)
        if search_results:
            context = _add_context(context, "REAL TIME WEB DATA", search_results)

    if "mac" in active_modules:
        mac_result = _timed("mac_action", mac_action, user_message)
        if mac_result == "MAC_TIMEOUT":
            return context, "My connection to DeepSeek timed out, sir. Try again in a moment."
        context = _add_context(context, "MAC ACTION RESULT", mac_result)

    if "calendar" in active_modules:
        calendar_result = _timed("calendar_action", calendar_action, user_message)
        if calendar_result == "NEEDS_EVENT_DETAILS":
            return context, "What would you like to call it, sir?"
        if calendar_result == "CALENDAR_FAILED":
            return context, "Couldn't create the event, sir — Calendar may need permission. Check System Settings → Privacy → Calendars."
        context = _add_context(context, "CALENDAR DATA", calendar_result)

    if "reminder" in active_modules:
        context = _add_context(context, "REMINDER RESULT", _timed("reminders_action", reminders_action, user_message))

    if "notes" in active_modules:
        context = _add_context(context, "NOTES RESULT", _timed("notes_action", notes_action, user_message))

    if "contacts" in active_modules:
        context = _add_context(context, "CONTACT INFO", _timed("contacts_action", contacts_action, user_message))

    if "homekit" in active_modules:
        context = _add_context(context, "LIGHT RESULT", _timed("homekit_action", homekit_action, user_message))

    if imessage_result and is_group_chat_request:
        context = _add_context(context, "GROUP CHAT TRANSCRIPT", imessage_result)

    if "system" in active_modules:
        context = _add_context(context, "SYSTEM INFO", _timed("system_action", system_action, user_message))

    if "browser" in active_modules:
        context = _add_context(context, "BROWSER RESULT", _timed("browser_action", browser_action, user_message))

    screen_triggered = False
    if "screen" in active_modules:
        screen_result = _timed("screen_action", screen_action, user_message)
        if screen_result:
            context = _add_context(context, "SCREEN CONTENT", screen_result)
            screen_triggered = True

    if not screen_triggered and any(trigger in user_message.lower() for trigger in SCREEN_AUTO_TRIGGERS):
        auto_screen = _timed("screen_action_auto", screen_action, user_message, True)
        if auto_screen:
            context = _add_context(context, "WHAT'S CURRENTLY ON SCREEN", auto_screen)

    if "pomodoro" in active_modules:
        context = _add_context(context, "POMODORO RESULT", _timed("pomodoro_action", pomodoro_action, user_message))

    if "timer" in active_modules:
        timer_result = _timed("timer_action", timer_action, user_message)
        if timer_result:
            return context, timer_result

    if "email" in active_modules:
        context = _add_context(context, "EMAIL DATA", _timed("email_action", email_action, user_message))

    if "gmail" in active_modules:
        context = _add_context(context, "GMAIL DATA", _timed("google_action", google_action, user_message))

    if "outlook" in active_modules:
        context = _add_context(context, "OUTLOOK DATA", _timed("microsoft_action", microsoft_action, user_message))

    if "discord" in active_modules:
        context = _add_context(context, "DISCORD RESULT", _timed("discord_action", discord_action, user_message))

    if "linkedin" in active_modules:
        context = _add_context(context, "LINKEDIN DATA", _timed("linkedin_action", linkedin_action, user_message))

    if "ui" in active_modules:
        context = _add_context(context, "UI ACTION RESULT", _timed("accessibility_action", accessibility_action, user_message))

    if "files" in active_modules:
        context = _add_context(context, "FILE SEARCH RESULT", _timed("file_search_action", file_search_action, user_message))

    if "exec" in active_modules:
        context = _add_context(context, "SCRIPT OUTPUT", _timed("execution_action", execution_action, user_message))

    if "git" in active_modules:
        context = _add_context(context, "GIT INFO", _timed("git_action", git_action, user_message))

    if "dnd" in active_modules:
        dnd_result = dnd_action(user_message)
        if dnd_result:
            return context, dnd_result

    rate_result = set_speak_rate(user_message)
    if rate_result:
        return context, rate_result

    return context, None


def _build_model_response(user_message, context, conversation_history):
    mode = route(user_message)
    messages = build_messages(user_message, context, conversation_history)
    if mode == "deep":
        response = call_deepseek(messages, model="deepseek-reasoner")
        if response:
            return response, mode
    return call_with_fallback(messages) or "APIs aren't responding right now. Try again in a second.", mode


def chat(user_message, conversation_history):
    started = time.time()
    fast_response = check_fast_path(user_message)
    if fast_response:
        _append_history(user_message, fast_response, conversation_history)
        return fast_response

    session_response = answer_session_query(user_message)
    if session_response:
        _append_history(user_message, session_response, conversation_history)
        return session_response

    cached_response = llm_cache_get(user_message)
    if cached_response:
        _append_history(user_message, cached_response, conversation_history)
        return cached_response

    if is_briefing_request(user_message):
        response = generate_briefing()
        finalize_chat(user_message, response, conversation_history)
        return response

    if is_agent_request(user_message):
        response = run_agent(user_message)
        if response:
            finalize_chat(user_message, response, conversation_history)
            return response

    special_response = oauth_action(user_message)
    if special_response:
        finalize_chat(user_message, special_response, conversation_history)
        return special_response

    if any(trigger in user_message.lower() for trigger in RULE_TRIGGERS):
        add_rule(user_message)

    active_modules, relevant_memories = _resolve_modules(user_message)
    context, direct_response = _prepare_context(user_message, active_modules, relevant_memories)
    if direct_response:
        finalize_chat(user_message, direct_response, conversation_history)
        return direct_response

    final_response, _ = _build_model_response(user_message, context, conversation_history)
    finalize_chat(user_message, final_response, conversation_history)
    llm_cache_set(user_message, final_response)
    logger.info("Legacy timing total: %.2fs", time.time() - started)
    return final_response


def chat_stream(user_message, conversation_history):
    started = time.time()
    fast_response = check_fast_path(user_message)
    if fast_response:
        _append_history(user_message, fast_response, conversation_history)
        yield fast_response
        return

    session_response = answer_session_query(user_message)
    if session_response:
        _append_history(user_message, session_response, conversation_history)
        yield session_response
        return

    cached_response = llm_cache_get(user_message)
    if cached_response:
        _append_history(user_message, cached_response, conversation_history)
        for sentence in _split_sentences(cached_response):
            yield sentence
        return

    if is_briefing_request(user_message):
        response = generate_briefing()
        finalize_chat(user_message, response, conversation_history)
        yield response
        return

    if is_agent_request(user_message):
        response = run_agent(user_message)
        if response:
            finalize_chat(user_message, response, conversation_history)
            yield response
            return

    special_response = oauth_action(user_message)
    if special_response:
        finalize_chat(user_message, special_response, conversation_history)
        yield special_response
        return

    if any(trigger in user_message.lower() for trigger in RULE_TRIGGERS):
        add_rule(user_message)

    active_modules, relevant_memories = _resolve_modules(user_message)
    context, direct_response = _prepare_context(user_message, active_modules, relevant_memories)
    if direct_response:
        for sentence in _split_sentences(direct_response):
            yield sentence
        finalize_chat(user_message, direct_response, conversation_history)
        return

    mode = route(user_message)
    messages = build_messages(user_message, context, conversation_history)
    collected = []
    for sentence in _stream_with_fallback(messages, mode):
        collected.append(sentence)
        yield sentence

    final_response = " ".join(collected).strip() or "APIs aren't responding right now. Try again in a second."
    finalize_chat(user_message, final_response, conversation_history)
    llm_cache_set(user_message, final_response)
    logger.info("Legacy timing total: %.2fs", time.time() - started)
