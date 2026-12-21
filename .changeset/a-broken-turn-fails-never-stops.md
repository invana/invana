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
