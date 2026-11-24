---
"invana": minor
---

Model's views column now has four groups, each view showing the engine's count: **Model** (Global model, Models), **Data** (Records, Loads), **Govern** (Worlds, Guardrails) and **Health** (Database; Usage, Performance and Growth follow). The tree column holds the Graph picker and a + for the open view (New model, New World, New guardrail, Upload a file), and lists what that view holds: models with their types, stitches, indexes and constraints; Stitches across models; Default and the Worlds; guardrails by rule; drift findings. A model's page has Board · Types · Versions.

**Connect** on the global model: drag a type onto another. Inside one model you get a new edge type for its draft. Across models you get a stitch (anchor or relationship) that is checked against the data before it is declared, and an anchor whose values don't match names better properties. A pair that is already stitched is refused and its stitch opens. A selected stitch opens a card where you can switch whether queries may cross it, or remove it. The Stitches page is gone.

Guardrails show their target, rule, matches and when each changed. New and Edit show what a target matches as you type it, and a target that matches nothing cannot be saved (`GET …/guardrails/matches`).
