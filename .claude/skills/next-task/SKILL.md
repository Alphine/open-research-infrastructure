---
name: next-task
description: Implement the next unfinished ORI task
argument-hint: "[task id]"
disable-model-invocation: true
---

Task requested: $ARGUMENTS (if empty, take "Next" from `docs/STATUS.md`).

1. Read `docs/STATUS.md`, then that task in `docs/tasks/0.1.md`. Confirm its dependencies are marked done; if not, stop and say which.
2. Read only the spec sections the task lists.
3. State in at most five lines what you will build and any question the spec does not answer. If there is such a question, stop and wait.
4. Follow the workflow in `CLAUDE.md`.
5. Finish with: files changed, the result line of `scripts/check.py`, reviewer findings and what you did with each, and anything not verified.

Do not start the following task.
