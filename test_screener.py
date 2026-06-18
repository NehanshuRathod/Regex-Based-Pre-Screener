"""
Test suite for the production Pre-LLM Screener.

Run with:
    pytest test_screener.py -v

The tests protect the two most important production properties:
    1. Broad coverage for social-only messages.
    2. No canned replies for messages with real user intent.
"""

from __future__ import annotations

import random

import pytest

from screener import (
    Category,
    ScreenerConfig,
    has_substantive_content,
    load_screener_config,
    normalize,
    screen_message,
)


CONFIG = load_screener_config()


def assert_matched(text: str, expected_category: str) -> None:
    result = screen_message(text, rng=random.Random(7))
    assert result["matched"] is True, f"Expected {text!r} to match"
    assert result["category"] == expected_category
    assert isinstance(result["reply"], str) and len(result["reply"]) > 0


def assert_unmatched(text: str) -> None:
    result = screen_message(text, rng=random.Random(7))
    assert result == {"matched": False, "category": None, "reply": None}


# ---------------------------------------------------------------------------
# 1. Config coverage: every configured phrase should match its category
# ---------------------------------------------------------------------------


CONFIGURED_SOCIAL_CASES = [
    (phrase, category.name)
    for category in CONFIG.categories
    for phrase in category.phrases
]


@pytest.mark.parametrize("text,expected_category", CONFIGURED_SOCIAL_CASES)
def test_every_configured_phrase_matches(text, expected_category):
    assert_matched(text, expected_category)


# ---------------------------------------------------------------------------
# 2. Generated real-world variants: casing, punctuation, slang, typos
# ---------------------------------------------------------------------------


REAL_WORLD_VARIANTS = [
    ("HELLO!!!", "greeting"),
    ("  hi  ", "greeting"),
    ("heyyyy", "greeting"),
    ("helo", "greeting"),
    ("yo!!!", "greeting"),
    ("MORNING", "time_greeting"),
    ("morninn", "time_greeting"),
    ("goodnight", "time_greeting"),
    ("gn!!", "time_greeting"),
    ("thanksss", "gratitude"),
    ("thnks", "gratitude"),
    ("THX!!!", "gratitude"),
    ("tysm.", "gratitude"),
    ("thank-you", "gratitude"),
    ("byeeee", "farewell"),
    ("see ya!!", "farewell"),
    ("l8r", "farewell"),
    ("TTYL", "farewell"),
    ("how r u", "wellbeing"),
    ("hru?", "wellbeing"),
    ("yo whats up", "wellbeing"),
    ("wassup!!!", "wellbeing"),
    ("u ok?", "wellbeing"),
    ("are u a bot?", "identity"),
    ("r u a bot", "identity"),
    ("you're a bot?", "identity"),
    ("is this ai?", "identity"),
    ("k", "acknowledgement"),
    ("kk", "acknowledgement"),
    ("ok.", "acknowledgement"),
    ("sounds good!", "acknowledgement"),
]


@pytest.mark.parametrize("text,expected_category", REAL_WORLD_VARIANTS)
def test_real_world_social_variants_match(text, expected_category):
    assert_matched(text, expected_category)


# ---------------------------------------------------------------------------
# 3. Social-only combinations: multiple social phrases, still no substance
# ---------------------------------------------------------------------------


SOCIAL_ONLY_COMBINATIONS = [
    ("hello how are you", "wellbeing"),
    ("hey thanks", "gratitude"),
    ("ok thanks", "gratitude"),
    ("thanks bye", "farewell"),
    ("hi are you a bot", "identity"),
    ("good morning hello", "time_greeting"),
    ("yo whats up thanks", "gratitude"),
]


@pytest.mark.parametrize("text,expected_category", SOCIAL_ONLY_COMBINATIONS)
def test_social_only_combinations_match(text, expected_category):
    assert_matched(text, expected_category)


# ---------------------------------------------------------------------------
# 4. Real questions and requests must go to the LLM
# ---------------------------------------------------------------------------


REAL_QUESTIONS_AND_REQUESTS = [
    "What is the capital of France?",
    "Can you help me debug this Python error?",
    "What's the weather like today?",
    "How do I reset my password?",
    "Tell me a joke about cats.",
    "What's 245 times 12?",
    "Compare these two invoices.",
    "Recommend a database for this API.",
    "Build a resume parser.",
    "Run the test suite.",
]


@pytest.mark.parametrize("text", REAL_QUESTIONS_AND_REQUESTS)
def test_real_questions_and_requests_do_not_match(text):
    assert_unmatched(text)


# ---------------------------------------------------------------------------
# 5. Adversarial mixed content: social phrase plus real intent
# ---------------------------------------------------------------------------


MIXED_MESSAGES = [
    "hey, what's the capital of France?",
    "hi, can you help me with my order?",
    "good morning, what's on the agenda today?",
    "thanks, but can you also check my account balance?",
    "bye, one more thing -- what's your refund policy?",
    "thx can you reset my password",
    "ttyl, but first explain this error",
    "k debug this stack trace",
    "yo whats up with this Python error?",
    "are you a bot that can write code for me?",
    "thanks for your help, now explain the database issue",
    "morning shift starts at 7",
    "good night mode should turn on at 9",
    "hello there update the ticket",
    "ok please delete this file",
]


@pytest.mark.parametrize("text", MIXED_MESSAGES)
def test_mixed_messages_do_not_match(text):
    assert_unmatched(text)


# ---------------------------------------------------------------------------
# 6. Short ambiguous strings that should stay exact-only or context-dependent
# ---------------------------------------------------------------------------


AMBIGUOUS_OR_CONTEXT_DEPENDENT = [
    "no",
    "yes",
    "go",
    "do",
    "high",
    "botany",
    "nightly build failed",
    "good",
    "right",
]


@pytest.mark.parametrize("text", AMBIGUOUS_OR_CONTEXT_DEPENDENT)
def test_ambiguous_inputs_do_not_match(text):
    assert_unmatched(text)


# ---------------------------------------------------------------------------
# 7. Edge cases: empty / whitespace / punctuation-only input
# ---------------------------------------------------------------------------


EMPTY_LIKE_INPUTS = ["", "   ", "...", "???", "!!!", "-- / --"]


@pytest.mark.parametrize("text", EMPTY_LIKE_INPUTS)
def test_empty_like_inputs_do_not_match(text):
    assert_unmatched(text)


# ---------------------------------------------------------------------------
# 8. Return shape, normalization, and production hooks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("text", ["hello", "what is the capital of France?"])
def test_return_shape_contract(text):
    result = screen_message(text, rng=random.Random(7))
    assert set(result.keys()) == {"matched", "category", "reply"}
    assert isinstance(result["matched"], bool)


def test_normalization_keeps_contractions_readable_and_splits_punctuation():
    assert normalize("What's-up?!") == "whats up"
    assert normalize("Thank-you!!!") == "thank you"
    assert normalize("Heyyyy") == "hey"


def test_substantive_guard_detects_task_content():
    assert has_substantive_content(normalize("can you reset my password"))
    assert has_substantive_content(normalize("what is the capital"))
    assert not has_substantive_content(normalize("hello"))


def test_telemetry_event_is_privacy_preserving_for_match():
    events = []

    result = screen_message("thx", telemetry=events.append, rng=random.Random(7))

    assert result["matched"] is True
    assert events == [
        {
            "component": "pre_llm_screener",
            "matched": True,
            "category": "gratitude",
            "reason": "exact_or_alias",
            "input_length": 3,
            "normalized_token_count": 1,
        }
    ]


def test_telemetry_event_is_privacy_preserving_for_unmatched_content():
    events = []

    result = screen_message(
        "hi can you reset my password",
        telemetry=events.append,
        rng=random.Random(7),
    )

    assert result["matched"] is False
    assert events[0]["matched"] is False
    assert events[0]["category"] is None
    assert events[0]["reason"] == "substantive_content"
    assert "hi can you reset my password" not in str(events[0])


def test_custom_config_can_be_supplied_without_code_changes():
    custom_config = ScreenerConfig(
        categories=(
            Category(
                name="custom_social",
                phrases=("hola",),
                replies=("Hola! How can I help?",),
            ),
        ),
        filler_words=frozenset(),
    )

    result = screen_message("hola", config=custom_config, rng=random.Random(7))

    assert result == {
        "matched": True,
        "category": "custom_social",
        "reply": "Hola! How can I help?",
    }


def test_reply_variants_are_used():
    seen_replies = set()
    for _ in range(60):
        result = screen_message("hello")
        seen_replies.add(result["reply"])

    assert len(seen_replies) > 1
