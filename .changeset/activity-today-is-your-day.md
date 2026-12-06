---
"invana": patch
"studio": patch
---

Activity's days are yours: the Dashboard, Events and their export take `tz`, so Today starts at your midnight, not UTC's, and agrees with the Runs count in Agents. The engine buckets sends by your hour (half-hour zones too) and serves every hour of the window, an empty one as zero, so Studio draws the chart as it comes.
