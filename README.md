# Pre-LLM Screener

A small, dependency-free Python service that sits between `BuildContext` and
the main LLM. It catches purely social messages and answers them with a canned
reply, skipping the LLM call entirely.

The core safety rule is unchanged:

> Only social-only messages may match. If a message contains a real question,
> request, command, fact, or task, the whole original message is forwarded to
> the LLM unchanged.

## Files

- `screener.py` - core logic: normalization, config loading, safe matching,
  fuzzy typo handling, and telemetry hooks.
- `screener_config.json` - configurable social phrases, slang variants,
  filler words, and reply variants.
- `test_screener.py` - expanded pytest suite covering configured phrases,
  real-world variants, adversarial mixed-content cases, telemetry, and custom
  config injection.
- `integration_example.py` - example `BuildContext -> Screener -> LLM` flow.
- `docs/PRODUCTION_UPGRADE_WRITEUP.md` - architecture and production notes.

## Usage

```python
from screener import screen_message

result = screen_message("yo whats up")
# {"matched": True, "category": "wellbeing", "reply": "..."}

result = screen_message("hey, what's the capital of France?")
# {"matched": False, "category": None, "reply": None}
```

Caller logic:

```python
result = screen_message(user_input)
if result["matched"]:
    return result["reply"]           # canned reply, no LLM call
return call_main_llm(user_input)     # forward original text unchanged
```

## Architecture

The production upgrade uses a conservative deterministic hybrid:

1. **External config.** Social examples and replies live in
   `screener_config.json`, so common variants can be updated without changing
   Python code.
2. **Exact and alias matching.** The config covers slang, abbreviations,
   texting shorthand, typos, compact forms, and punctuation-free forms such as
   `thx`, `ttyl`, `morning`, `how r u`, `yo whats up`, and `k`.
3. **Social-sequence matching.** Harmless combinations such as `hey thanks` or
   `hello how are you` can match without enumerating every combination.
4. **Substantive-content guard.** Likely real questions, requests, commands,
   numbers, and task-domain words are rejected before fuzzy matching.
5. **Narrow fuzzy matching.** Edit distance catches small typos and elongations
   only for short, non-substantive messages. Very short phrases remain
   exact-only to avoid collisions like `go` vs. `yo`.

This avoids embedding models or classifiers for now. That keeps runtime cost,
memory, deployment complexity, and the future JavaScript port close to the
original implementation while substantially improving social-only coverage.

## Categories

Configured categories:

- `time_greeting`
- `farewell`
- `gratitude`
- `wellbeing`
- `identity`
- `acknowledgement`
- `greeting`

`acknowledgement` was added to safely handle short social-only messages such as
`k`, `ok`, `kk`, `got it`, and `sounds good`. Context-dependent answers such as
`yes` and `no` are intentionally not matched.

## Observability

`screen_message()` accepts an optional telemetry callback:

```python
events = []
screen_message("thx", telemetry=events.append)
```

Events include safe aggregate fields only:

- `matched`
- `category`
- `reason`
- `input_length`
- `normalized_token_count`

Raw user text is not included. Use these events to track matched rate,
unmatched rate, category distribution, and drift.

## Custom Config

You can supply a config object directly:

```python
from screener import Category, ScreenerConfig, screen_message

config = ScreenerConfig(
    categories=(
        Category(
            name="custom_social",
            phrases=("hola",),
            replies=("Hola! How can I help?",),
        ),
    ),
    filler_words=frozenset(),
)

screen_message("hola", config=config)
```

Or point to another JSON file:

```python
screen_message("hello", config_path="path/to/screener_config.json")
```

## Running Tests

```bash
python -m pytest test_screener.py -q
```

Current suite: 283 passing tests covering:

- Every configured phrase
- Slang, abbreviations, casing, punctuation, compact forms, and typos
- Social-only phrase combinations
- Real questions and task requests that must not match
- Adversarial mixed social plus substantive content
- Empty and punctuation-only input
- Ambiguous short strings such as `yes`, `no`, `go`, and `right`
- Return shape contract
- Telemetry behavior
- Custom config injection

## JavaScript Port Notes

The implementation still uses only portable primitives:

- JSON config
- Regex normalization
- Token matching
- Dynamic-programming Levenshtein distance
- Plain dictionaries/objects

The port should be mechanical. Keep the config schema stable and port the test
cases alongside the implementation.
