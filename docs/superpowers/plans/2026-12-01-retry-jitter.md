# Retry jitter test coverage — implementation plan

See the [design](../specs/2026-12-01-retry-jitter-design.md).

## Change checkpoints

The primary agent applies each checkpoint separately, presents the entire
diff, and waits for explicit human confirmation of review and staging
before authoring the next tracked-file change. Stage only on a separate
explicit request.

1. Save the design and this implementation plan, as required by the
   contributor guide.
2. Address the asynchronous delay finding in `tests/test_utilities.py`:
   patch `utilities.uniform` and use an awaitable mock for
   `utilities.asyncio.sleep`. Cover `jitter=0.25`, omitted jitter, and
   explicit `jitter=0.0`. Assert deterministic delays, sampling bounds,
   attempt count, return value, and awaited sleeps.
3. Address the synchronous delay finding in `tests/test_utilities.py` with
   equivalent coverage, recording calls to `utilities.sleep`.
4. Complete validation coverage in `tests/test_utilities.py`: parameterize
   accepted endpoints `0.0` and `1.0`, and invalid values `-0.01`, `1.01`,
   and `float("nan")`. Check rejection when calling the decorator factory
   and verify that the error identifies the permitted range.

Use standard-library mocks with local setup rather than new shared
helpers. Keep production code, the public interface, `no_backoff`, existing
random-state tests, and the correct `mkdocs.yaml` reference unchanged.

## Verification

- After each test checkpoint, run
  `hatch test -py 3.10 tests/test_utilities.py -k retry`.
- After the final checkpoint, run `make test` for formatting, lint, type
  checking, and the full suite.
- Report any integration-test failures with their cause.
