# Pre-LLM Screener Upgrade Guide

This guide explains the cleaned-up `MASTER_PROMPT.md`, what changed, and how to
use it to drive the production upgrade of the Pre-LLM Screener.

## What Changed

The master prompt was rewritten to make the request easier for an engineer or
AI coding agent to execute correctly.

- Fixed encoding artifacts and replaced broken punctuation with plain ASCII.
- Reorganized the prompt into clear sections: context, constraints,
  limitations, architecture, coverage, production readiness, deliverables, and
  quality bar.
- Made the all-or-nothing matching rule the central non-negotiable requirement.
- Clarified that broader social-message coverage must not create false
  positives for mixed or actionable messages.
- Added explicit architecture options to evaluate instead of only expanding a
  hardcoded phrase list.
- Added required latency, cost, dependency, configuration, and JavaScript
  portability analysis.
- Expanded the testing requirement to include generated real-world variants and
  adversarial mixed-content cases.
- Added production-readiness topics such as observability, drift monitoring,
  concurrency, rollout, and failure behavior.

## How To Use The Master Prompt

1. Place the current screener implementation files next to the prompt:
   `screener.py`, `test_screener.py`, `integration_example.py`, and `README.md`.
2. Give the full prompt to the engineer or coding agent responsible for the
   upgrade.
3. Require them to read the current files before proposing changes.
4. Confirm they understand the strict invariant: only social-only messages may
   match.
5. Have them evaluate the architecture options before implementation.
6. Ask them to generate positive examples for all social categories.
7. Ask them to generate adversarial negative examples that mix social phrases
   with real user intent.
8. Implement the chosen approach.
9. Run the full test suite and add new tests for every new behavior.
10. Produce the final explanation of what changed and why.

## Information The Upgrade Must Preserve

- The screener exists to avoid unnecessary LLM calls.
- A canned reply is safe only for purely social messages.
- Any real question, request, instruction, decision, or informative content must
  go to the main LLM unchanged.
- The original message should never be partially rewritten or stripped.
- The solution should remain practical to port to JavaScript later.

## Expected Implementation Output

The upgraded work should include:

- A clear architecture recommendation.
- Updated screener code.
- Expanded test coverage.
- A short engineering writeup.
- Production notes for monitoring, configuration, rollout, and future porting.

## Validation Checklist

Before accepting the upgrade, verify that:

- Social-only variants such as `thx`, `ttyl`, `morning`, and `yo whats up`
  match the correct category.
- Mixed-content messages such as `hey can you debug this` do not match.
- Pure questions and requests still go to the LLM.
- Empty or punctuation-only input does not match.
- Category names and return shape stay stable unless a migration note explains
  the change.
- Tests cover both broad positive examples and hard negative examples.
- The architecture writeup explains latency, cost, dependencies, configuration,
  observability, and JavaScript portability.

## Suggested Next Steps After Implementation

1. Run the expanded test suite locally.
2. Add metrics for matched rate, unmatched rate, and category distribution.
3. Log safe aggregate signals instead of raw user text when possible.
4. Roll out behind a feature flag or percentage gate.
5. Review production misses and false-positive reports regularly.
6. Update external configuration for phrases, examples, thresholds, and replies
   without requiring a code deploy.
