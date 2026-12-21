---
"invana": minor
---

Publishing a model follows the design canvas.

- The Publish modal lists every check the engine ran (names unique, edge type ends, one key, well-formed types,
  stitch ends, Worlds' filters, sampled data against changed ranges, new rules) with its outcome; one that refuses or
  warns lists what it found under it.
- It says what reads the model (the Worlds that see it, the stitches ending in it and whether publishing keeps them)
  and whether the draft is breaking, in the engine's words.
- What changes shows the kind as a badge and the two versions as column heads; the note is *Note for the history*.
- `GET …/models/{model}/draft/check` answers `checks` (`code`, `label`, `outcome`, `detail`) and `breaking`
  (`breaking`, `why`); every issue and precheck names its `check`. A range the draft changes is sampled against the
  data: a value it does not take is a `range` precheck that warns.
