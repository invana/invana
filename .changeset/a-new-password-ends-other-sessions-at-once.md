---
"invana": patch
---

Changing your password ends your other sessions at once: each must sign in again on its next request. The session you changed it in goes on, and your API keys keep working. Signing out, and a password the operator sets, end a session's access just as promptly.

Access tokens issued before this upgrade are no longer accepted. Studio renews its own; a script that holds one signs in again, and API keys are not affected.
