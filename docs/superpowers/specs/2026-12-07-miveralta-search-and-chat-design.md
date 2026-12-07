# Miveralta Search and Daily Chat Design

## Scope and baseline

MIV-10 is already merged in `main`; this change does not replay it. One
feature branch and PR will deliver MIV-11 knowledge search and MIV-12's
daily Android interaction on top of its existing confirmation/action
contract.

## Design

The backend adds authenticated, paginated search over captures. PostgreSQL
full-text search and structured filters are always available. Optional
pgvector embeddings augment, never replace, lexical ranking; sending
capture text to the embedding provider requires explicit embedding
configuration and is disabled by default. Search applies `ContentAccess`
in SQL before retrieving snippets or constructing citations. Answers are
extractive, with source references and uncertainty rather than ungrounded
LLM summaries.

The Android start screen becomes the member's conversation: a scrollable,
restorable message list, text composer, and existing record/preview/send
flow. Pending clarification, choice and MIV-10 confirmation interactions
are rendered inline and use the established single-use API. A hamburger
menu provides history, Inbox and search; later domains, notifications,
profile and settings are clearly marked unavailable rather than showing
empty or fabricated data. Search results navigate to authorized source
captures.

## Data flow and safety

An enrolled device submits captures through the existing offline queue.
The app loads the member's current conversation/messages and pending
interactions. Search query → scoped SQL filters → lexical ranking plus
optional version-matched vectors → authorized snippets and citations.
Provider embeddings are a derived index only; visibility changes and
deletion remove/revoke derived rows. No external action executes from a
search result.

## Acceptance

- Search results are ranked for lexical queries and semantically similar
  queries when embeddings are configured; private captures never appear
  to another member, including in snippets or references.
- Indexing is retryable, idempotent and versioned; inaccessible records
  are removed from derived search data when visibility changes.
- Android opens directly to chat, restores messages after restart, sends
  text through the offline queue, supports voice preview/send, and renders
  pending interactions inline with explicit actions.
- Search is reachable from the hamburger menu; history remains reachable;
  no dashboard, bottom tabs, or admin UI appears in member navigation.
- English and Russian strings and accessibility labels cover new controls,
  loading, empty and error states.

## Assumptions

- The bundled PR includes only new MIV-11/MIV-12 changes; MIV-10 is its
  merged base.
- MIV-11's source set is current captures. Domain entities do not exist yet.
- Embeddings use the existing optional OpenAI worker credentials and a
  versioned fixed-dimensional model; no real provider requests are part
  of tests.
- Non-search domain, notification, profile and settings destinations are
  informative disabled states in this ticket, not fabricated CRUD.
- Staging is not modified; read-only inspection still showed migration
  `0005` at design time.
