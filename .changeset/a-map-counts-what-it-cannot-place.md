---
"invana": patch
---

A map's "have no position" note counts every record the map leaves off: one whose latitude or longitude is out of range or not a number, as well as one with no value. A map that a follow-up adds to an open board uses `INVANA_MAP_BASEMAP` at once, so with `none` it asks no map service for anything, without a refresh.
