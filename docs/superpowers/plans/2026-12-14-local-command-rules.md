# Local Command Rules Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Let the Assistant propose a personal task or a one-time personal reminder without sending Capture data off the server.

**Architecture:** Add a pure local processor at the existing `CaptureWork → ProcessingResult` seam. Use the existing Conversation and owner-bound confirmation transaction, with a separate snapshot policy for private task creation. Keep save-only as the default and rollback mode.

**Tech Stack:** Python 3.13, Pydantic, PostgreSQL, pytest, Docker Compose.

## 1. Lock down the processing contract

Files: `backend/app/domains/capture/local_rules.py`, `backend/app/domains/capture/processing.py`, `backend/tests/test_assistant.py`.

- [ ] Define `async def process_local_command(work: CaptureWork) -> ProcessingResult` using the existing `Processor` contract. Type-check with `poetry run mypy app`.
- [ ] Add API-through-worker tests to `backend/tests/test_assistant.py`: submit `Создай задачу: Купить молоко` and `Remind me tomorrow at 09:00: Buy milk`; call `process_once` with the local processor; assert one capture-linked confirmation and no domain record before confirmation. Confirm via the enrolled owner and assert one private task or one reminder for that owner. Reject and replay with the existing interaction endpoint; assert no second record. Run `poetry run pytest -q tests/test_assistant.py -k local_command` and observe missing confirmations.
- [ ] Add cases for no title, no time, DST overlap, a recurring reminder, a multi-command turn, a URL-only Capture, audio and `Обновить календарь`. Assert a localized clarification or honest non-execution reply, no Action, and no provider calls.

## 2. Implement local proposals and confirmations

Files: `backend/app/domains/capture/local_rules.py`, `backend/app/domains/capture/actions.py`, `backend/app/domains/capture/processing.py`.

- [ ] Recognize anchored RU/EN forms with a colon delimiter: `Создай задачу: <title>` / `Create task: <title>` and `Напомни мне <date and time>: <title>` / `Remind me <date and time>: <title>`. Preserve title case; enforce existing schema length limits before building a proposal. Treat a title as literal text, not instructions; refuse a second command or recurring schedule instead of applying part of it.
- [ ] Resolve the reminder phrase with `resolve(phrase, now=work.received_at, timezone=work.timezone)` (use the normal UTC clock when no receipt time is present). Require one exact future instant. Prompt with a complete example when title or time is missing or ambiguous.
- [ ] Stage private task creation under a distinct `confirm-private-task-v1` snapshot for `task.create`; keep existing assignment semantics unchanged. Require owner/family match, an active, non-superseded Capture and a private owner-scoped task. Use the existing confirmation transaction and interaction-derived idempotency key. Reuse the existing reminder snapshot with `recipient_type="member"` and no recurrence. Never use task auto-execution for a local proposal.
- [ ] Run `poetry run pytest -q tests/test_assistant.py tests/test_captures.py tests/test_family_domains.py`; expect all passing, including unchanged external-processor behavior.

## 3. Wire local mode and verify rollout

Files: `backend/app/core/config.py`, `backend/scripts/capture_jobs.py`, `deploy/web-folders/compose.snippet.yaml`, `deploy/README.md`, `data_flow.md`, `state_machines.md`.

- [ ] Add tests for default save-only mode, worker selection with local rules, and rejection of local rules combined with OpenAI or external embeddings. Exercise local mode with outbound provider calls forbidden.
- [ ] Add `MIVERALTA_LOCAL_RULES_ENABLED`, default `false`, wired only into the worker from `ASSISTANT_LOCAL_RULES_ENABLED`. Reject its combination with `ai_enabled` or `embeddings_enabled`; use the local processor even when no network-backed worker feature is configured. Do not configure any other integration.
- [ ] Document supported examples, the confirmation and data paths, and rollback by clearing the local-rules flag. Run `poetry run ruff check .`, `poetry run ruff format --check .`, `poetry run mypy app tests scripts`, and `poetry run pytest -q` from `backend/`.
- [ ] Verify on the staged image with a synthetic enrolled member: receipt or prompt in Conversation, unchanged records before confirmation, exactly one record after confirmation, and no external AI traffic. Do not enable the mode on production until the staged checks pass and production rollout is authorized.
