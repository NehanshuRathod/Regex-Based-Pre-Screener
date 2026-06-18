# Production Upgrade Writeup

## Summary

The screener has been upgraded from a small phrase-list prototype into a
config-driven, production-oriented social-intent gate.

The chosen architecture is a conservative deterministic hybrid:

- Exact and alias matching for known social-only variants.
- Social-sequence matching for harmless combinations of social phrases.
- A substantive-content guard before fuzzy matching.
- Narrow edit-distance matching only for short, non-substantive inputs.
- External JSON configuration for phrases, replies, and filler words.

This approach was chosen over embeddings or a classifier because the service
exists to avoid LLM/model cost. A model would add runtime cost, memory, model
artifact management, threshold tuning, and JavaScript-port complexity. The
current hybrid keeps the cheap fast path while improving coverage for real user
phrases like `thx`, `ttyl`, `morning`, `how r u`, `yo whats up`, and `k`.

## What Changed

1. Added `screener_config.json`.
   Social phrases, slang variants, replies, and filler words now live outside
   the code.

2. Rebuilt `screener.py`.
   The code now loads and validates config, compiles normalized phrase forms,
   checks exact aliases, covers social-only phrase sequences, rejects obvious
   task content, and then applies narrow fuzzy matching.

3. Added the `acknowledgement` category.
   This covers short social-only acknowledgements such as `k`, `ok`, `kk`,
   `got it`, and `sounds good`. Context-dependent `yes` and `no` remain
   unmatched.

4. Added telemetry hooks.
   `screen_message()` can emit privacy-preserving events for matched/unmatched
   rate, category distribution, and match reason without logging raw user text.

5. Expanded tests.
   The suite now covers every configured phrase, real-world variants,
   social-only combinations, adversarial mixed-content messages, ambiguous
   short strings, telemetry, and custom config injection.

6. Updated documentation.
   The README now explains the production architecture, config flow,
   observability, test coverage, and JavaScript port notes.

## Safety Boundary

The most important invariant remains:

> If a message contains any real informative or actionable content, it must not
> receive a canned reply.

The implementation protects that boundary in layers:

- Exact matching requires the whole normalized message to match a configured
  social phrase or alias.
- Social-sequence matching succeeds only when every non-filler token can be
  covered by known social phrases.
- Substantive-content patterns reject common questions, requests, commands,
  domain words, and numeric task inputs before fuzzy matching.
- Fuzzy matching is limited to short messages and requires matching token
  counts plus matching first characters.

Examples that correctly fall through to the LLM:

- `hey, what's the capital of France?`
- `thx can you reset my password`
- `ttyl, but first explain this error`
- `k debug this stack trace`
- `yo whats up with this Python error?`
- `are you a bot that can write code for me?`

## Production Notes

Recommended metrics:

- Total screened messages.
- Matched rate.
- Unmatched rate.
- Category distribution.
- Match reason distribution.
- False-positive reports.
- Missed social-only phrase reports.

Recommended rollout:

1. Deploy behind a feature flag.
2. Start in shadow mode and log only telemetry events.
3. Compare would-have-matched results against existing behavior.
4. Enable for a small traffic percentage.
5. Review false positives before increasing rollout.
6. Update `screener_config.json` as new safe variants are found.

Config management:

- Keep `screener_config.json` owned by product/engineering.
- Require tests for every new phrase or category.
- Treat new categories as a response-contract change and document them.
- Prefer exact aliases over loosening fuzzy thresholds.

Multi-turn context:

- The screener is still single-turn by default.
- Context-dependent replies such as `yes`, `no`, or `sure` are intentionally
  not matched.
- If later needed, add an explicit conversation-state input rather than
  guessing from the current message alone.

Multi-language:

- The current config targets English.
- Add language-specific config files rather than mixing languages in one large
  phrase table.
- Keep categories stable across locales when possible.

JavaScript port:

- Port `normalize`, `strip_filler`, Levenshtein, config loading, and the test
  cases directly.
- Keep the JSON schema unchanged.
- Avoid adding Python-only dependencies unless the JS port plan changes.

## Verification

Command run:

```bash
python -m pytest test_screener.py -q
```

Result:

```text
283 passed
```

One local pytest cache warning appeared on Windows, but it did not affect the
test result.
