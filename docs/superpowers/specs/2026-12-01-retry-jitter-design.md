# Retry jitter test coverage — design

## Goal

Complete the deterministic retry jitter coverage requested in the
[latest review of pull request #42](https://github.com/enorganic/decorative-secrets/pull/42#pullrequestreview-6141963187),
including the broader validation coverage selected by the human.

The local branch matches the reviewed head,
`cc12dc9fe2b24a719d7053494076351e719d7966`. Both inline review threads are
resolved, but the latest review still identifies missing nonzero jitter
tests for asynchronous and synchronous retries. Validation coverage is also
missing. The existing retry tests pass: 21 passed on Python 3.10.

## Approach

Add tests in `tests/test_utilities.py` using standard-library mocks and
local setup. Exercise the existing production behavior without changing the
public interface or the shared `no_backoff` fixture.

For each retry path, use a function that fails twice and succeeds on its
third attempt:

- With `jitter=0.25`, patch `utilities.uniform` to return `0.75` and `1.25`.
  Assert both calls use bounds `(0.75, 1.25)` and the recorded sleep delays
  are `[1.5, 5.0]`.
- With omitted jitter and explicit `jitter=0.0`, assert delays `[2, 4]` and
  no calls to `utilities.uniform`.
- Assert the successful return value, three attempts, and exactly two
  sleeps. For asynchronous retries, assert both sleeps were awaited.

Patch `utilities.sleep` for synchronous retries and
`utilities.asyncio.sleep` with an awaitable mock for asynchronous retries.
Keep the existing random-state tests.

Validate the shared decorator factory separately: accept `0.0` and `1.0`,
and reject `-0.01`, `1.01`, and `float("nan")` with `ValueError` mentioning
the permitted range.

## Review and verification

Follow the separate change checkpoints in the
[implementation plan](../plans/2026-12-01-retry-jitter.md). Show each entire
change set and wait for explicit confirmation of review and staging before
authoring the next change. Stage only on a separate explicit request.

Run the focused retry tests after each test checkpoint and `make test`
after the final checkpoint. Report any integration-test failures with their
cause.
