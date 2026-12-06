---
"invana": patch
---

Each person's default storage keeps to their own prefix, `users/<user id>`, in the shared bucket; before, every person's default storage listed everyone's files. Existing default storage gains the prefix on migrate; files already at the bucket's root stay there until moved. A file listing that leaves out paths the LLM's cap does not reach now records one refused step for them, and tells the LLM how many it held back instead of answering as if the folder were empty.
