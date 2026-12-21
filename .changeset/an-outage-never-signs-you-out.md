---
"invana": minor
---

An engine that can't be reached never signs anyone out; Studio says it is down and reconnects by itself.

- **Only the engine ends a session.** A refresh answered `401` signs out; a refresh with no answer or a
  `5xx` keeps the session. Before, any failed refresh signed the person out, and one with no answer left a
  reload spinning.
- **Health before an outage.** A call with no answer or a `5xx` makes Studio ask `/health` and
  `/health/ready`. Both answering means the call failed alone, and it shows its own error; `/health`
  failing twice, 2 s apart, means the engine is down; `/health/ready` refusing means its database is.
- **One strip above every page** reads `Can't reach the Invana engine.` (or `The engine can't reach its
  database.`), counts down to the next check (10, 20, 30, then every 60 s) and offers **Try now**; it checks
  at once when the browser is back online or the tab is shown. Once the engine answers, `Connected again.`
  shows for a moment and the open page reads again.
- **Pages keep what they read**, and `Stale` ends the header's trail on every page. Writes stay enabled and fail in place;
  none is sent again by itself.
- **Opening Studio while the engine is down** shows that on the whole page with the same countdown, never
  the sign-in page; the session is restored once the engine answers.
- **Sign out works while the engine is down.** It signs out at once; the engine revokes the session
  when it next answers, and a reload never restores it in between.
- **A call with no answer says what the engine's health says**, wherever Studio shows an error:
  `Checking the engine…` while it is checked, then `That request failed. The engine is running.` or
  `Can't reach the Invana engine.` A sign-in with no answer says the engine can't be reached.
- **A session restore that fails with a `5xx` no longer spins forever**: the whole page reads `Your session
  couldn't be restored.` with the engine's reference, and retries the restore on the same countdown.
