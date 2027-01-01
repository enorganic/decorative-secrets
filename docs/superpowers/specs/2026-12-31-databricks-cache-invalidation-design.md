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

Address the follow-up installer review comments in separate checkpoints.
For Databricks Runtime, append `$HOME/bin` to the bootstrap script's PATH
before checking for an installed CLI. This matches the official runtime
installation directory and preserves the caller's existing executable
priority. Verify fresh installation and repeat-run detection with the real
CLI. Then pin and verify downloaded installer artifacts in a separate
checkpoint while retaining the default `make install` bootstrap behavior.

Pin Databricks CLI 1.34.0, GitHub CLI 2.108.0, Hatch 1.18.2, uv 0.14.0,
and actions-lock 0.5.1. Record the corresponding GitHub release asset
SHA-256 digests in `scripts/install/installer-artifacts.sha256`; the shared download
helper requires a matching reviewed entry and verifies the downloaded bytes
before extraction or execution. Download Databricks binaries directly and
limit elevation to installing the verified executable.

Install GitHub CLI from its verified ZIP archive into `$HOME/.local/bin`
on Windows. Retain discovery of an existing installation through the
persisted Windows PATH. The Makefile already adds the user binary
directory for the subsequent environment-creation steps.

Install the verified actions-lock binary at a persistent versioned data
path, then register it with `gh extension install .`. This uses gh's public
local-extension interface and keeps its installation independent of GitHub
authentication. For an update, revise the pin and digest, remove the
registered extension, and rerun the installer.

On x86-64 and ARM64 musl Linux, bootstrap uv from its verified release
archive. The x86-64 standalone Hatch archive's bundled Python failed uv
inspection during validation, so both musl architectures use this fallback.
Create an isolated Hatch environment using the existing Python 3.11-or-later
interpreter and install the pinned dependencies from
`scripts/install/hatch-requirements.txt` with required hashes and wheels only.
Regenerate that lock file from `scripts/install/hatch-requirements.in` using
`make upgrade`. Keep existing-tool checks and the
Databricks Runtime installation-directory handling.

Keep the three entry points (`databricks.sh`, `gh.sh`, and `hatch.sh`), the
shared `common.sh`, the artifact manifest, and both Hatch requirements files
together in `scripts/install/`. Run `scripts/install/upgrade.py` from
`make upgrade` to refresh release versions and published asset digests and
advance versioned workflow actions to their latest stable tags. Regenerate
the universal Hatch dependency lock for Python 3.11 and later, refresh the
action commit lock, and upgrade the dependencies in each project environment
through the same target. Preserve explicitly selected workflow branch refs.

Accept the latest-release shortcut only when its tag starts with the
requested product prefix before parsing the version. A mismatched prefix
must fall through to the existing paginated release selection, which applies
the same prefix requirement. This prevents a different product's versioned
release from being selected in a shared repository.

Align the project metadata, default environment, test matrix, and static
analysis configuration with the Python 3.11 minimum.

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
