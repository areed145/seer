# Changelog

All notable changes to this project are documented here, in [Keep a Changelog](https://keepachangelog.com) form.

## Unreleased

### Fixed

- `${NAME}` in the `token` of `dispatch`, `lattice` and a neighbor reads the environment, as the docs said. Before, Seer sent the text `${NAME}` itself (areed145/relay#80).
- VS Code picks this folder's own `.venv`: the dev kit no longer sets `python.defaultInterpreterPath` to `${workspaceFolder}/...`, which reported an invalid interpreter in the multi-root workspace, and the dev container writes `/workspaces/ops-os.code-workspace` (areed145/relay#133).

### Added

- Lessons are recalled by entity and relationship before words (areed145/relay#104). With `lattice.url` set, a lesson
  about something upstream applies while that has an open case in Dispatch, one about something downstream applies
  because this affects it, and one that only shares words with the question is marked as one that may not apply. An
  answer's `recalled` says why each lesson was picked.
- The shared developer kit's work tracking: bug and gap issue forms, a pull request template that links its issue, a Triage workflow that keeps the `needs triage` label honest, a Drills workflow that runs the five drills in `relay/drill/` against each change, and a shorter "Working here" section in `CLAUDE.md`.
