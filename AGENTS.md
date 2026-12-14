# Imitation Krab

A local, scoped work mailbox for cooperating software agents (`README.md`). It is in
maintenance mode: security upgrades and fixes for critical problems only, no new features.

## Checking a change

Run `make setup` once, then `make check`. It runs what CI's required check runs: lint, the
tests with their branch-coverage floor, the wheel (`package`) and the Docker image (`image`).
`make help` lists the words.

## How a change lands

A pull request to `main` whose `check / required` passes; the owner merges it. Nobody pushes to `main` directly.

## Rules for this repository

- Maintenance mode: a change is a security upgrade or a fix for a critical problem.
- No token, password or key goes in a file, a test or a commit.
- `make image` builds and checks the image under a tag of its own and never touches a server
  that is already running.
