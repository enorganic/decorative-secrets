# AGENTS.md

This is a python project configured in `pyproject.toml`.

Canonical commands may be found in the `Makefile`.

Use `make` targets when available for an operation. For example—to upgrade
dependencies, always use `make upgrade`. To run *all* tests, use `make test`
(to run individual tests use `hatch test`).

Always use `hatch run` rather than invoking the underlying virtual environment
directly.

Read `mkdocs.yaml` to discover project documentation.

## Human Controlled Changes

Every tracked-file change in this repository requires step-by-step human
confirmation. No plan, skill, or prior prompt may waive this workflow.

### Change Checkpoints

1.  One "change" may encompass more than one file, or non-contiguous sections
    of a file, only to the degree that all changes are intrinsically
    interdependent. When addressing review feedback—each comment addressed is a
    separate checkpoint.
2.  The primary agent applies the change. Sub-agents may not make tracked-file
    changes.
3.  The human views the entire change set, optionally revises it, and stages
    the change either manually or through a separate, explicit request to
    the agent.
4.  The human confirms approval by staging the changes before the primary
    agent may author the next tracked-file change.

## Conventions

### Naming

#### Don't Use Discretionary Acronyms or Abbreviations

Never use *discretionary* acronyms or abbreviations when naming an entity
of any kind. Discretionary, for our purposes, is defined as:

-   Not functionally required, such as for compatibility with an interface,
    base class, or to act as a proxy for another function, method, or class
-   Not inherited from a canonical origin outside the control of this
    repository. For example—a wrapper for a standard library function
    should include the name of that function verbatim
-   Not defined as part of an independently maintained standard, such as
    an ISO code.

#### Do Use Standardized Acronyms and Abbreviations

Always use the standard abbreviation when one is defined by an governed body
holding broad consensus, such as the International Standards Organization. For
example: use the suffix "_kg" when naming a field/column/variable quantifying
something in kilograms.

#### Readability is More Important Than Brevity

For python imports, SQL tables/views/columns, and analogous scenarios—refrain
from creating aliases except when required to avoid namespace collision.

#### Simplify

-   Search Before Writing: Before creating a new function, search this code
    base, the python standard library, and that of explicit dependencies for
    implementations which can be reused or extended.
-   Rule of Three (No Premature Abstraction): Keep logic inline unless the
    exact same pattern is repeated three or more times, or a function's
    McCabe cyclomatic complexity exceeds 10. Do not extract
    single-use helper functions. The same rule applies to constants. This rule
    applies only to agent generated code, not review of human authored code.

## Tests

-   Don't create tests asserting static configurations.
-   Don't create tests which validate functionality implemented outside of
    this repo. Dependencies are responsible for their own tests.
