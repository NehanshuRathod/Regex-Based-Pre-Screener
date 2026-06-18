"""
Pre-LLM Screener Service
========================

Sits between the BuildContext service and the Main LLM.

Purpose:
    Catch purely social / boilerplate messages and answer them directly with a
    canned reply -- skipping the LLM call entirely. This saves LLM tokens, CPU,
    RAM, and latency for messages that do not need real reasoning.

Production matching philosophy:
    The screener is deliberately conservative about false positives. A message
    is matched only when the whole message can be explained as social-only
    text. If any real question, request, command, fact, or task-like content is
    present, the original message is returned as unmatched and should be sent
    to the LLM unchanged.

Architecture:
    1. Config-driven examples and replies live in screener_config.json.
    2. Exact/alias matching handles common slang, abbreviations, and regional
       forms.
    3. Social-sequence matching allows harmless combinations such as
       "hey thanks" or "hello how are you".
    4. A substantive-content guard blocks likely requests/questions before
       fuzzy matching is attempted.
    5. Fuzzy matching is kept narrow and only runs on short, non-substantive
       messages to catch typos and elongations.

Return shape:
    {
        "matched": bool,
        "category": str | None,
        "reply": str | None
    }
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
import logging
from pathlib import Path
import random
import re
from typing import Callable, Iterable, Mapping, Sequence


LOGGER = logging.getLogger(__name__)
DEFAULT_CONFIG_PATH = Path(__file__).with_name("screener_config.json")


ScreenEventSink = Callable[[dict], None]


DEFAULT_FILLER_WORDS = frozenset(
    {
        "a",
        "again",
        "boss",
        "bro",
        "bruh",
        "buddy",
        "dear",
        "dude",
        "everyone",
        "folks",
        "friend",
        "guys",
        "just",
        "kindly",
        "lot",
        "lots",
        "maam",
        "man",
        "mate",
        "now",
        "ok",
        "okay",
        "please",
        "pls",
        "plz",
        "really",
        "sir",
        "so",
        "team",
        "there",
        "then",
        "too",
        "very",
        "yall",
    }
)


# These patterns are not the primary matcher. They are a safety barrier before
# fuzzy matching, where a loose edit-distance match would be riskiest.
SUBSTANTIVE_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"\b(what|whats|when|where|why|who|which|whose|whom)\b",
        r"\b(how)\s+(do|does|did|can|could|would|should|to|many|much|long|far)\b",
        r"\b(can|could|would|will|should)\s+(you|u|ya)\b",
        r"\b(help|debug|explain|write|create|make|show|tell|find|check|fix|reset|calculate|summarize|translate|generate|give|send|book|order|review|build|update|delete|install|run|compare|choose|recommend)\b",
        r"\b(password|account|refund|weather|capital|python|error|code|api|database|invoice|price|policy|schedule|email|file|resume|application|ticket|bug|login|payment|address)\b",
        r"\b\d+\b",
    )
)


@dataclass(frozen=True)
class Category:
    """Configured intent category."""

    name: str
    phrases: tuple[str, ...]
    replies: tuple[str, ...]


@dataclass(frozen=True)
class ScreenerConfig:
    """Runtime configuration loaded from JSON."""

    categories: tuple[Category, ...]
    filler_words: frozenset[str]


@dataclass(frozen=True)
class CompiledPhrase:
    """Normalized phrase forms used by the matcher."""

    category_name: str
    replies: tuple[str, ...]
    raw: str
    core: str
    compact: str
    tokens: tuple[str, ...]


@dataclass(frozen=True)
class CompiledCategory:
    """Category plus compiled phrase forms."""

    name: str
    replies: tuple[str, ...]
    phrases: tuple[CompiledPhrase, ...]


@dataclass(frozen=True)
class CompiledConfig:
    """Immutable compiled matcher state."""

    categories: tuple[CompiledCategory, ...]
    filler_words: frozenset[str]
    phrases_by_first_token: Mapping[str, tuple[CompiledPhrase, ...]]
    category_priority: Mapping[str, int]


# ---------------------------------------------------------------------------
# 1. Normalization and configuration
# ---------------------------------------------------------------------------


def normalize(text: str) -> str:
    """
    Lowercase, trim, split punctuation, and collapse exaggerated letters.

    Examples:
        "Heyyyy!!"        -> "hey"
        "  Thanksssss  "  -> "thanks"
        "Good Morning."   -> "good morning"
    """
    if not text:
        return ""

    text = text.lower().strip()

    # Keep contractions compact ("what's" -> "whats") but split other
    # punctuation so "thanks/bye" is treated as two words, not one.
    text = re.sub(r"['’`]", "", text)
    text = re.sub(r"[^\w\s]", " ", text)

    # Collapse 3+ repeated characters down to 1 (heyyyy -> hey, nooo -> no).
    text = re.sub(r"(.)\1{2,}", r"\1", text)

    text = re.sub(r"\s+", " ", text).strip()
    return text


def strip_filler(
    text: str,
    filler_words: Iterable[str] | None = None,
) -> str:
    """Remove harmless social padding words, leaving the core phrase."""
    filler = set(filler_words or DEFAULT_FILLER_WORDS)
    tokens = text.split()
    stripped = [token for token in tokens if token not in filler]
    return " ".join(stripped).strip()


def load_screener_config(path: str | Path = DEFAULT_CONFIG_PATH) -> ScreenerConfig:
    """Load and validate the external screener configuration."""
    config_path = Path(path)
    raw_config = json.loads(config_path.read_text(encoding="utf-8"))

    raw_categories = raw_config.get("categories")
    if not isinstance(raw_categories, list) or not raw_categories:
        raise ValueError("screener config must contain a non-empty categories list")

    categories = []
    seen_names = set()
    for raw_category in raw_categories:
        if not isinstance(raw_category, dict):
            raise ValueError("each category must be an object")

        name = str(raw_category.get("name", "")).strip()
        phrases = tuple(
            phrase.strip()
            for phrase in raw_category.get("phrases", [])
            if isinstance(phrase, str) and phrase.strip()
        )
        replies = tuple(
            reply.strip()
            for reply in raw_category.get("replies", [])
            if isinstance(reply, str) and reply.strip()
        )

        if not name:
            raise ValueError("each category must have a name")
        if name in seen_names:
            raise ValueError(f"duplicate category name: {name}")
        if not phrases:
            raise ValueError(f"category {name!r} must contain phrases")
        if not replies:
            raise ValueError(f"category {name!r} must contain replies")

        seen_names.add(name)
        categories.append(Category(name=name, phrases=phrases, replies=replies))

    raw_filler_words = raw_config.get("filler_words", [])
    config_filler_words = {
        normalize(word)
        for word in raw_filler_words
        if isinstance(word, str) and normalize(word)
    }
    filler_words = frozenset(DEFAULT_FILLER_WORDS | config_filler_words)

    return ScreenerConfig(categories=tuple(categories), filler_words=filler_words)


def compile_config(config: ScreenerConfig) -> CompiledConfig:
    """Precompute normalized forms for fast, thread-safe matching."""
    compiled_categories = []
    phrases_by_first_token: dict[str, list[CompiledPhrase]] = {}
    category_priority: dict[str, int] = {}

    for priority, category in enumerate(config.categories):
        category_priority[category.name] = priority
        compiled_phrases = []

        for phrase in category.phrases:
            normalized = normalize(phrase)
            core = strip_filler(normalized, config.filler_words) or normalized
            compact = core.replace(" ", "")
            tokens = tuple(core.split())
            if not core or not tokens:
                continue

            compiled_phrase = CompiledPhrase(
                category_name=category.name,
                replies=category.replies,
                raw=phrase,
                core=core,
                compact=compact,
                tokens=tokens,
            )
            compiled_phrases.append(compiled_phrase)
            phrases_by_first_token.setdefault(tokens[0], []).append(compiled_phrase)

        if not compiled_phrases:
            raise ValueError(f"category {category.name!r} has no usable phrases")

        compiled_categories.append(
            CompiledCategory(
                name=category.name,
                replies=category.replies,
                phrases=tuple(compiled_phrases),
            )
        )

    indexed_phrases = {
        first_token: tuple(
            sorted(phrases, key=lambda phrase: len(phrase.tokens), reverse=True)
        )
        for first_token, phrases in phrases_by_first_token.items()
    }

    return CompiledConfig(
        categories=tuple(compiled_categories),
        filler_words=config.filler_words,
        phrases_by_first_token=indexed_phrases,
        category_priority=category_priority,
    )


@lru_cache(maxsize=8)
def get_compiled_config(path: str = str(DEFAULT_CONFIG_PATH)) -> CompiledConfig:
    """Load and compile config once per path."""
    return compile_config(load_screener_config(path))


def reload_default_config() -> CompiledConfig:
    """Clear the config cache and reload the default JSON file."""
    get_compiled_config.cache_clear()
    return get_compiled_config()


# Backward-compatible category data for callers/tests that imported it before.
_DEFAULT_RAW_CONFIG = load_screener_config()
CATEGORIES = [
    {
        "name": category.name,
        "phrases": list(category.phrases),
        "replies": list(category.replies),
    }
    for category in _DEFAULT_RAW_CONFIG.categories
]


# ---------------------------------------------------------------------------
# 2. Matching helpers
# ---------------------------------------------------------------------------


def levenshtein(a: str, b: str) -> int:
    """Standard edit distance between two strings (no external deps)."""
    if a == b:
        return 0
    if len(a) == 0:
        return len(b)
    if len(b) == 0:
        return len(a)

    prev_row = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr_row = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr_row[j] = min(
                prev_row[j] + 1,
                curr_row[j - 1] + 1,
                prev_row[j - 1] + cost,
            )
        prev_row = curr_row
    return prev_row[-1]


def fuzzy_tolerance(phrase: str) -> int:
    """
    Scale allowed edit distance with phrase length.

    Very short phrases remain exact-only because one edit on "hi", "yo", or
    "ok" collides with many unrelated short words.
    """
    length = len(phrase.replace(" ", ""))
    if length <= 2:
        return 0
    if length <= 6:
        return 1
    return 2


def _candidate_forms(normalized: str, filler_words: Iterable[str]) -> set[str]:
    core = strip_filler(normalized, filler_words)
    forms = {normalized, normalized.replace(" ", "")}
    if core:
        forms.add(core)
        forms.add(core.replace(" ", ""))
    return forms


def _find_exact_match(
    normalized: str,
    compiled_config: CompiledConfig,
) -> CompiledPhrase | None:
    forms = _candidate_forms(normalized, compiled_config.filler_words)

    for category in compiled_config.categories:
        for phrase in category.phrases:
            if phrase.core in forms or phrase.compact in forms:
                return phrase
    return None


def _cover_social_sequence(
    normalized: str,
    compiled_config: CompiledConfig,
) -> tuple[CompiledPhrase, ...] | None:
    """
    Return phrase coverage when every non-filler token is social-only.

    This lets harmless combinations match without adding every possible
    combination to the config, e.g. "hey thanks" or "hello how are you".
    """
    tokens = tuple(strip_filler(normalized, compiled_config.filler_words).split())
    if not tokens:
        return None

    def visit(index: int) -> tuple[CompiledPhrase, ...] | None:
        while index < len(tokens) and tokens[index] in compiled_config.filler_words:
            index += 1

        if index >= len(tokens):
            return tuple()

        for phrase in compiled_config.phrases_by_first_token.get(tokens[index], ()):
            end = index + len(phrase.tokens)
            if tokens[index:end] == phrase.tokens:
                rest = visit(end)
                if rest is not None:
                    return (phrase,) + rest

        return None

    matched_phrases = visit(0)
    if not matched_phrases:
        return None
    return matched_phrases


def _choose_sequence_phrase(
    phrases: Sequence[CompiledPhrase],
    compiled_config: CompiledConfig,
) -> CompiledPhrase:
    """Choose the most specific category among a social-only phrase sequence."""
    return min(
        phrases,
        key=lambda phrase: compiled_config.category_priority[phrase.category_name],
    )


def has_substantive_content(normalized: str) -> bool:
    """
    Detect obvious real work/questions before fuzzy matching.

    Exact social matches are evaluated before this function, so social phrases
    like "how are you" and "are you a bot" remain valid even though they look
    question-like.
    """
    return any(pattern.search(normalized) for pattern in SUBSTANTIVE_PATTERNS)


def _find_fuzzy_match(
    normalized: str,
    compiled_config: CompiledConfig,
) -> CompiledPhrase | None:
    core = strip_filler(normalized, compiled_config.filler_words)
    if not core:
        return None

    # Fuzzy is intentionally not used for longer messages; exact aliases and
    # social-sequence coverage should handle those safely.
    if len(core.split()) > 6 or len(core) > 48:
        return None

    compact_core = core.replace(" ", "")
    core_tokens = tuple(core.split())

    for category in compiled_config.categories:
        for phrase in category.phrases:
            tolerance = fuzzy_tolerance(phrase.core)
            if tolerance == 0:
                continue

            if (
                core[0] == phrase.core[0]
                and len(core_tokens) == len(phrase.tokens)
                and levenshtein(core, phrase.core) <= tolerance
            ):
                return phrase

            if (
                compact_core[0] == phrase.compact[0]
                and len(core_tokens) == len(phrase.tokens)
                and levenshtein(compact_core, phrase.compact) <= tolerance
            ):
                return phrase

    return None


def _emit_event(
    telemetry: ScreenEventSink | None,
    *,
    user_input: str,
    normalized: str,
    matched: bool,
    category: str | None,
    reason: str,
) -> None:
    """Emit privacy-preserving observability data without raw user text."""
    event = {
        "component": "pre_llm_screener",
        "matched": matched,
        "category": category,
        "reason": reason,
        "input_length": len(user_input or ""),
        "normalized_token_count": len(normalized.split()),
    }

    if telemetry is not None:
        try:
            telemetry(dict(event))
        except Exception:  # pragma: no cover - observability must not break flow.
            LOGGER.exception("pre_llm_screener telemetry sink failed")

    LOGGER.debug("pre_llm_screener event", extra={"screener_event": event})


def _reply_for(phrase: CompiledPhrase, rng: random.Random | None) -> str:
    chooser = rng if rng is not None else random
    return chooser.choice(phrase.replies)


def _matched_result(phrase: CompiledPhrase, rng: random.Random | None) -> dict:
    return {
        "matched": True,
        "category": phrase.category_name,
        "reply": _reply_for(phrase, rng),
    }


def _unmatched_result() -> dict:
    return {"matched": False, "category": None, "reply": None}


# ---------------------------------------------------------------------------
# 3. Core screener function
# ---------------------------------------------------------------------------


def screen_message(
    user_input: str,
    *,
    config: ScreenerConfig | None = None,
    config_path: str | Path | None = None,
    telemetry: ScreenEventSink | None = None,
    rng: random.Random | None = None,
) -> dict:
    """
    Screen a single user message.

    Optional parameters are production hooks:
        config/config_path: supply external examples/replies without code edits.
        telemetry: receive safe match/unmatch counters for metrics.
        rng: inject deterministic randomness in tests.
    """
    normalized = normalize(user_input)

    if config is not None:
        compiled_config = compile_config(config)
    else:
        compiled_config = get_compiled_config(str(config_path or DEFAULT_CONFIG_PATH))

    if not normalized:
        _emit_event(
            telemetry,
            user_input=user_input,
            normalized=normalized,
            matched=False,
            category=None,
            reason="empty",
        )
        return _unmatched_result()

    exact_match = _find_exact_match(normalized, compiled_config)
    if exact_match is not None:
        _emit_event(
            telemetry,
            user_input=user_input,
            normalized=normalized,
            matched=True,
            category=exact_match.category_name,
            reason="exact_or_alias",
        )
        return _matched_result(exact_match, rng)

    if not strip_filler(normalized, compiled_config.filler_words):
        _emit_event(
            telemetry,
            user_input=user_input,
            normalized=normalized,
            matched=False,
            category=None,
            reason="empty",
        )
        return _unmatched_result()

    sequence_match = _cover_social_sequence(normalized, compiled_config)
    if sequence_match is not None:
        phrase = _choose_sequence_phrase(sequence_match, compiled_config)
        _emit_event(
            telemetry,
            user_input=user_input,
            normalized=normalized,
            matched=True,
            category=phrase.category_name,
            reason="social_sequence",
        )
        return _matched_result(phrase, rng)

    if has_substantive_content(normalized):
        _emit_event(
            telemetry,
            user_input=user_input,
            normalized=normalized,
            matched=False,
            category=None,
            reason="substantive_content",
        )
        return _unmatched_result()

    fuzzy_match = _find_fuzzy_match(normalized, compiled_config)
    if fuzzy_match is not None:
        _emit_event(
            telemetry,
            user_input=user_input,
            normalized=normalized,
            matched=True,
            category=fuzzy_match.category_name,
            reason="fuzzy_typo",
        )
        return _matched_result(fuzzy_match, rng)

    _emit_event(
        telemetry,
        user_input=user_input,
        normalized=normalized,
        matched=False,
        category=None,
        reason="no_match",
    )
    return _unmatched_result()


# ---------------------------------------------------------------------------
# 4. Manual smoke test when run directly
# ---------------------------------------------------------------------------


if __name__ == "__main__":
    samples = [
        "Hello",
        "heyyyy",
        "morning",
        "yo whats up",
        "thx",
        "ttyl",
        "k",
        "Are you a human or a bot?",
        "What is the capital of France?",
        "hey, what's the weather today?",
    ]
    for sample in samples:
        print(f"{sample!r:45} -> {screen_message(sample)}")
