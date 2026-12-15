# Changelog

## Unreleased

- A model's tool call whose arguments are an empty or whitespace-only string is now read as `{}` instead
  of refusing the reply. Malformed, non-object, null and missing arguments are still refused, and the
  tool's schema still applies.
- A tool may offer a read-only `reconcile` check. On an explicit resume, clear evidence settles an
  unknown effect through the same one-winner path as `resolve`. Automatic resume never runs it, a
  not-completed answer does not send the effect again, and inconclusive evidence leaves the barrier.
- Resolving an unknown direct tool command records its closing result outside the model transcript.
- Added opt-in automatic resume: `resume="auto"` with an async `resume_actor` continues the turns that
  this application's recovery closes. It requires `recover_interval`.
- Added `recover_interval`, which repeats recovery while the application is open.
- The session service's PostgreSQL recovery now runs in small passes that skip busy sessions, so a
  busy worker, a large backlog or one corrupt session no longer fails it. Calling `recover` directly is unchanged.
- The terminal session list keeps the highlighted session across refreshes and opens the session chosen with Enter.
