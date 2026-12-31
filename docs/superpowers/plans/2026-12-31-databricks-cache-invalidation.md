# Databricks cache invalidation review feedback — implementation plan

See the [design](../specs/2026-12-31-databricks-cache-invalidation-design.md).

## Change checkpoints

The primary agent applies each checkpoint separately, presents the entire
change set, and waits for human confirmation of review and staging before
authoring the next tracked-file change. Stage only on a separate explicit
request. Each review comment is addressed in its own checkpoint.

1. Save the design and this implementation plan, as required by the
   contributor guide.
2. Address the secret-function typing comment:
   extend the existing callable protocol and cache-clearing decorator to
   support both public functions without changing their call signatures or
   runtime identities. Attach the correct private cache-clearing method
   to each function, remove the secret function's `attr-defined`
   suppression, and cover its public attribute in the existing
   `TYPE_CHECKING` block.
3. Address the workspace-client regression-test comment:
   call `get_databricks_workspace_client.cache_clear()`, verify that
   identical public calls hit the same cache, clear it again through the
   public method, and verify a cache miss and a fresh working client on
   the next identical call. Clean up through the public method.
4. Address the secret regression-test comment:
   use the existing real Databricks test secret, verify a repeated public
   lookup hits the cache, call `get_databricks_secret.cache_clear()`, and
   verify that the next identical lookup misses the cache and returns the
   expected value. Restore the environment and clear the cache during
   cleanup.
5. Move the reusable typing adapter into `decorative_secrets._utilities`:
   expose `FunctionParameters`, `FunctionReturn_co`,
   `FunctionWithCacheClear`, and `ExposeCacheClear` publicly. Update the
   Databricks imports and decorators to use the shared implementation.

## Verification

- For checkpoint 2, run `hatch fmt --check` and `hatch run mypy`.
  Check a temporary consumer file to confirm that both public attributes
  type-check and invalid call arguments are still rejected. Run
  `hatch test -py 3.12 tests/test_databricks.py::test_pickle_workspace_client`
  and
  `hatch test -py 3.12 tests/test_databricks.py::test_get_databricks_secret_ignores_unrelated_env_changes`.
- After each runtime-test checkpoint, run the new test with `hatch test`
  against the real Databricks workspace.
- For checkpoint 5, verify that a temporary consumer can import the public
  helpers independently of Databricks, use them with a different return
  type, and retain argument and return-type checking.
- After the final checkpoint, run `make test` for formatting, lint, type
  checking, and the full suite. Use `OP_BIOMETRIC_UNLOCK_ENABLED=true` when
  needed to select the working 1Password desktop integration.
- Once an addressed change has been pushed and verified, reply to its
  review thread with the implementation and validation details, then
  resolve that thread. Leave outstanding threads open.
