---
"invana": patch
---

A turn that breaks fails in place; it is never left running, and a bug is never kept as a stop.

- **The engine:** an unexpected error mid-turn saves the turn `failed` and ends its stream with `error`
  (`internal_error`, `An unexpected error occurred.` and the `request_id`). Before, the turn was saved
  `stopped`, as if the person had stopped it, and the stream broke off. Only the person's Stop, or a client
  that went away, saves a turn `stopped`.
- **Studio:** a turn's stream that ends without `done` or `error` fails the turn, `The answer stopped
  arriving.`, with the steps it had. Before, the turn stayed `running` and the composer stayed busy until a
  reload. Agent runs read their stream the same way.
- **An answer that stops arriving asks the engine's health**: the turn reads `The answer stopped arriving.
  Checking the engine…`, then `… The engine is running.` or `… Can't reach the Invana engine.` (with the banner),
  and the conversation is read again so the saved turn shows as the engine kept it. Agent runs and request
  decisions word it the same way.
- **A stopped answer carries its reference and Retry**: `assistant.stopped · reference <request_id>`, and
  **Retry** asks the same question again. Every alert for a code the spec names now shows the engine's
  `request_id` beside its code when it has one.
- **A failed turn's footer says it failed**: `The run failed.` and `Failed after` the time it ran, never
  `Answered in 0 ms`.
