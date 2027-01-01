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
6. Address the Databricks Runtime installer PATH comment:
   append `$HOME/bin` to the script's PATH when
   `DATABRICKS_RUNTIME_VERSION` is set, before the initial executable
   lookup. Preserve the caller's existing command priority and verify
   both fresh installation and detection of an existing runtime install.
7. Address installer artifact pinning and integrity verification in a
   separate checkpoint, preserving the automatic bootstrap steps in
   `make install`. Download fixed release assets and verify their reviewed
   SHA-256 digests before extracting or executing them. Share download and
   extraction handling across the three installers. Install a verified
   actions-lock binary through gh's supported local-extension mechanism.
   Use the musl Hatch fallback with a verified uv binary and
   hash-locked, wheel-only Python dependencies.
   Keep all installer scripts and supporting files under `scripts/install/`,
   including the release-pin updater. Chain release-pin and workflow-version
   updates, Hatch dependency lock generation, action commit lock generation,
   and all existing environment dependency upgrades through `make upgrade`.
   Align the minimum supported Python version across project configuration
   and the musl Hatch bootstrap with Python 3.11.
8. Address the release-prefix selection review comment:
   require the latest release's tag to start with the requested product
   prefix before accepting its semantic version. Keep the existing
   paginated fallback for releases belonging to a different product.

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
- For checkpoint 6, run the real installer in an isolated Linux container
  with the runtime installation flag set and `$HOME/bin` absent from the
  caller's PATH. Verify that a fresh install succeeds and a repeat run
  detects the installed CLI. Compare with the original script's failure.
- For checkpoint 7, exercise fresh installs and repeat runs with real CLI
  binaries in Linux containers, including the x86-64 and ARM64 musl Hatch
  fallback.
  Verify native macOS artifacts and extension registration in isolated
  data directories. Corrupt a copied digest manifest and confirm a real
  download is rejected before installation. Check all shell scripts with
  `bash -n` and report Windows execution as unverified without a Windows
  runner.
  Exercise the complete `make upgrade` target in a disposable checkout,
  verify that old release pins and action tags advance, and ensure missing
  integrity metadata causes the updater to fail before writing files.
- For checkpoint 8, reproduce the mismatched-prefix acceptance using live
  GitHub release metadata, then verify that it is rejected after the fix.
  Check matching product prefixes and an empty prefix against live releases,
  and run formatting, lint, and type checks.
- After the final checkpoint, run `make test` for formatting, lint, type
  checking, and the full suite. Use `OP_BIOMETRIC_UNLOCK_ENABLED=true` when
  needed to select the working 1Password desktop integration.
- Once an addressed change has been pushed and verified, reply to its
  review thread with the implementation and validation details, then
  resolve that thread. Leave outstanding threads open.
