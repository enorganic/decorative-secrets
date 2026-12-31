# Databricks cache invalidation review feedback — design

## Goal

Address the three remaining review threads on
[pull request #43](https://github.com/enorganic/decorative-secrets/pull/43):

- Expose `get_databricks_secret.cache_clear` in its static type.
- Verify that `get_databricks_workspace_client.cache_clear()` invalidates
  the cache used by the next identical public call.
- Verify that `get_databricks_secret.cache_clear()` invalidates the cache
  used by the next identical secret lookup.

The workspace-client typing comment has already been addressed and
resolved. The secret function still assigns its cache-clearing attribute
with an `attr-defined` suppression. Existing runtime tests clear private
caches rather than exercising either public cache-clearing method.

## Approach

Extend the existing workspace-client typing adapter to support both public
functions and their different return types. Preserve parameter names,
defaults, keyword-only arguments, and return types with `ParamSpec` and a
covariant return type. A callable protocol declares `cache_clear`, and a
decorator configured with the appropriate underlying cache-clearing method
attaches it to the original function. Returning the original function
preserves its runtime signature, name, and documentation.

Remove the secret function's `attr-defined` suppression. Add its public
cache-clearing call to the existing `TYPE_CHECKING` block so the project's
type check covers both public attributes.

Add separate runtime regression tests for the two public methods. Establish
that repeated identical calls use the cache, clear it through the public
method, then verify that the next identical call misses the appropriate
underlying cache. Check the workspace-client result and the known test
secret against the real Databricks workspace. Use existing authentication
and environment handling; do not mock external systems or expose secrets
in test output. Clear the affected cache during cleanup.

For reuse in other modules, move the typing adapter into
`decorative_secrets._utilities` and expose `FunctionParameters`,
`FunctionReturn_co`, `FunctionWithCacheClear`, and `ExposeCacheClear` as
public symbols. Databricks imports the decorator from that shared module.
The adapter remains independent of Databricks types and preserves the
decorated functions' signatures, return types, and runtime identities.

## Review and verification

Follow the separate checkpoints in the
[implementation plan](../plans/2026-12-31-databricks-cache-invalidation.md).
Each review comment is a separate checkpoint. Present the complete change
set and wait for human confirmation of review and staging before changing
tracked files again. Stage only on a separate explicit request.

Verify formatting, lint, and types for the typing revision, and exercise
the existing real Databricks tests covering workspace clients and secret
retrieval. Run each new regression test when it is added. Run `make test`
after the final checkpoint. Report integration failures separately from
code failures. Reply to and resolve a review thread only after its fix is
pushed to the pull request and verified.
