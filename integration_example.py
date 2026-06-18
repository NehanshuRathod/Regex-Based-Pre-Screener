"""
Integration example: how this screener plugs into the existing pipeline.

    User input -> BuildContext service -> [Pre-LLM Screener] -> Main LLM
                                                |
                                                v (if matched)
                                          Canned response

This file is illustrative -- `call_main_llm` is a stub standing in for
whatever your actual LLM call looks like.
"""

from screener import screen_message


def call_main_llm(context: str, user_input: str) -> str:
    """Stub representing the existing 'Main LLM' full-processing call."""
    return f"[LLM would process]: context={context!r}, input={user_input!r}"


def build_context(user_input: str) -> str:
    """Stub representing the existing 'BuildContext service'."""
    return f"context-for:{user_input}"


def handle_user_message(user_input: str) -> str:
    """
    Full pipeline as shown in the diagram:
    User input -> BuildContext -> Pre-LLM Screener -> (Canned reply | Main LLM)
    """
    context = build_context(user_input)

    screen_result = screen_message(user_input)

    if screen_result["matched"]:
        # Matched: skip the LLM entirely, return the canned reply.
        return screen_result["reply"]

    # Not matched: forward to the Main LLM as usual.
    return call_main_llm(context, user_input)


if __name__ == "__main__":
    test_inputs = [
        "hey",
        "thanks so much!",
        "What's the capital of France?",
        "hi, can you help me reset my password?",
    ]
    for inp in test_inputs:
        print(f"Input: {inp!r}")
        print(f"  -> {handle_user_message(inp)}")
        print()
