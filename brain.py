"""Compatibility wrapper around the structured tool-calling Iris runtime."""

from tool_runtime import (
    build_messages as _tool_build_messages,
    chat as _tool_chat,
    chat_stream as _tool_chat_stream,
    conversation_history as _conversation_history,
    finalize_chat as _tool_finalize_chat,
    logger,
)

conversation_history = _conversation_history


def build_messages(user_message, context):
    """Build messages for LLM with personality, history, and context."""
    return _tool_build_messages(user_message, context)


def finalize_chat(user_message, full_response, tool_calls=None, tool_results=None):
    """Save memory and update conversation history after a streamed response."""
    return _tool_finalize_chat(user_message, full_response, tool_calls, tool_results)


def chat(user_message):
    return _tool_chat(user_message)


def chat_stream(user_message):
    yield from _tool_chat_stream(user_message)
    return


if __name__ == "__main__":
    logger.info("Iris is online.")
    logger.info("Type 'quit' to exit")

    while True:
        user_input = input("You: ").strip()
        if user_input.lower() == "quit":
            logger.info("Iris: Going offline.")
            break
        if not user_input:
            continue
        response = chat(user_input)
        logger.info("Iris: %s", response)