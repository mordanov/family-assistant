# Local task and reminder commands

The Assistant recognizes explicit Russian and English text commands for creating
a personal task or a one-time personal reminder. The first release uses local
rules on the Assistant server. It does not enable OpenAI or send Capture text,
Conversation history, audio or attachments to an external processor.

## Conversation behavior

- For a recognized command, propose exactly one Action using the existing typed
  confirmation flow. Tasks are private and owned by the sender; reminders are
  for the sender. Create a record only after the sender confirms the exact
  proposal. Rejecting, replaying or confirming as another member must not create
  an additional record.
- If a title, reminder date or time is missing or ambiguous, ask for a complete
  command with the missing details. Reuse local date, time-zone and daylight
  saving validation; never silently guess between ambiguous times. A corrected
  command can produce a new proposal, but a clarification cannot execute it.
- If the text contains multiple commands, requests an unsupported operation
  (including calendar updates or recurring reminders), or is not recognized,
  preserve the original and reply that no action was taken. For unsupported
  media and links, preserve the original and explain that local rules require
  a text command. Do not fetch links or transcribe attachments.
- Every newly processed Capture gets a visible result, clarification, or honest
  receipt. Old Captures are not replayed. Google Calendar, Kitchen, Movie
  Catalog, and push delivery setup are outside this change.

## Processing and rollout

Use the existing capture worker, Action validation and confirmation, and
Conversation persistence. Add local rules behind an explicit worker mode.
Local-mode processing must not initialize or call the external AI provider or
send Capture data for external embeddings. Preserve save-only processing as
the rollback path. No new Android interaction or database migration is planned.

Verify with synthetic Russian and English examples: task and reminder
confirmation, missing or ambiguous details, unsupported input (including
«Обновить календарь»), cancel and replay, and no outbound provider calls.
Before enabling the mode in production, verify the released worker and a
synthetic chat flow; do not activate or configure other integrations.
