# Changelog

## Unreleased

- Added opt-in automatic resume: `resume="auto"` with an async `resume_actor` continues the turns that
  this application's recovery closes. It requires `recover_interval`.
- Added `recover_interval`, which repeats recovery while the application is open.
- The session service's PostgreSQL recovery now runs in small passes that skip busy sessions, so a
  busy worker, a large backlog or one corrupt session no longer fails it. Calling `recover` directly is unchanged.

- The terminal session list keeps the highlighted session across refreshes and opens the session chosen with Enter.
