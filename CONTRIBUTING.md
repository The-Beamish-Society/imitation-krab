# Contributing to imitation-krab

Thank you for helping improve imitation-krab. The project is deliberately a
small, local coordination service rather than a general chat platform,
workflow engine, agent runtime, or integration hub. Focused fixes and narrow
features that preserve that boundary are welcome.

Participation in the project is governed by the
[Code of Conduct](CODE_OF_CONDUCT.md).

## Before opening an issue

- Search the existing issues first.
- Use the bug form for reproducible incorrect behavior.
- Use the feature form to explain the concrete coordination problem and the
  smallest server-side change that would solve it.
- Keep credentials, bearer tokens, private message content, database files,
  and other sensitive data out of issues and logs.
- Do not publicly disclose a suspected vulnerability. Follow
  [SECURITY.md](SECURITY.md) instead.

Feature proposals should explain why the behavior belongs in Krab rather than
in an agent, an external orchestrator, GitHub/GitLab, or an operating-system
sandbox. Repository discovery, code execution, credential brokering, plugins,
remote platform synchronization, and general workflow configuration remain
outside the project.

## Development setup

The runtime uses Python 3.11 or newer and has no third-party package
dependencies. Run the source tree without installing it:

```console
PYTHONPATH=src python3 -m imitation_krab --version
```

For an editable environment:

```console
make setup
```

It creates `.venv` and installs `.[test]` there.

The `test` extra is development-only. The installed daemon and CLI retain zero
third-party runtime dependencies. Schema validation is part of the complete
suite and must fail loudly rather than be skipped when its test dependencies
are absent.

Do not put development databases, pepper files, tokens, or exported backups in
the repository.

## Branch roles

A release is a `vX.Y.Z` tag on `main`. The latest one, `v0.8.3`, is the stable
baseline: deploy a release, not whatever `main` holds between two of them.

Branch from `main`, and merge back through a pull request. Admit new work through
a bounded issue and release decision first.

The branches named after past releases are kept as they are. A fix goes into the
next release: the release workflow refuses a tag on any other branch.

## Tests and verification

Run what CI runs, from the repository root:

```console
make check
```

| Command | What it proves |
|---|---|
| `make lint` | No obvious mistakes (ruff) |
| `make test` | The complete suite, with branch coverage at or above 85% |
| `make package` | The wheel installs cleanly, starts, and carries its schemas, also when built as a release builds it |
| `make image` | The Docker image builds, starts, and answers its health check (needs Docker) |

A pull request shows the same names, and cannot be merged into `main` until
`check / required` is green. The shared workflow behind them is
[The Beamish Society's repository standard](https://github.com/The-Beamish-Society/.github).

For behavior changes:

1. Start with a failing test that demonstrates the contract.
2. Cover both the successful path and relevant rejection/rollback paths.
3. Temporarily introduce a focused mutation in the new behavior and confirm
   the relevant test fails, then restore the implementation. A mutation-testing
   package and survivor hunt are not required.
4. Run the complete suite after focused verification.

Keep tests deterministic, local, and independent of network services. The HTTP
tests use local socket pairs and should not require permission to bind a port.

## Contracts, storage, and security

- Keep authenticated control metadata separate from `untrusted_text`.
- Never derive identity, authority, routing, or execution from message prose.
- Preserve project, session, participant, and delivery isolation.
- Treat idempotency, optimistic concurrency, and atomic rollback as public
  behavior rather than implementation details.
- Add an explicit, transactional migration for every database schema change.
  Test migration from the immediately previous schema and verify foreign-key
  integrity and rollback behavior.
- Update the schemas under `schemas/v1/` when a response shape changes. Those
  schemas are closed, so even an additive response field can break strict
  consumers.
- Update README and security documentation when commands, deployment steps,
  visibility, trust boundaries, or compatibility change.

Do not weaken loopback-by-default deployment, exact container-host opt-in,
token handling, terminal-safe output, bounded pagination/long polling, or
database-size protections without a clear threat-model review.

## Pull requests

Keep each pull request focused. Include:

- the problem and the deliberately bounded solution;
- explicit non-goals when scope could be misunderstood;
- related issue links, if any;
- the exact verification commands and results;
- migration and compatibility notes when applicable; and
- documentation/schema updates required by the change.

Review your own diff before requesting review. Remove debug artifacts and
generated state, and do not mix unrelated formatting or refactoring into a
behavioral change.

Agent-assisted contributions are welcome. The submitting contributor remains
responsible for reviewing the resulting diff, preserving source attribution,
running the verification, and explaining the change accurately.

## Releases

The package version in `pyproject.toml` and `imitation_krab.__version__` must
match. An annotated `vX.Y.Z` tag triggers the pinned release workflow, which
refuses a tag/version mismatch. The tag must be on the commit that a pull request's
merge made on `main`, after `check / required` passed there; the tip of the merged
branch is refused. The workflow then runs `make dist`, which builds one universal
wheel, installs that same file in a clean environment, and compares its schema
catalog to the source. It verifies the wheel's SHA-256 checksum and creates the
GitHub release with only the wheel and `SHA256SUMS`. It never replaces a published
file, and refuses a tag that already has a release, so do not create the release by
hand.

Do not hand-publish a release wheel from an untagged tree. Krab does not publish
to PyPI and does not maintain a separate client package.
