# Use cases

A use case is one domain, worked all the way through — the models it needs, the agents that run in it,
the projects and schedules that drive them, and the stories a person actually lives through.

They exist for two reasons: to check that the features compose into something someone would use, and
to give a new reader a concrete thing to hold while they read
[`docs/for-developers/`](../docs/for-developers/README.md).

| Use case | Domain |
|---|---|
| [finance · stock-market](finance/stock-market/user-stories.md) | Intraday and swing trading on the NSE — six domain models, four agents, a trading day that opens itself |

## What a use case holds

| Piece | What it is |
|---|---|
| User stories | Numbered, by phase, each naming the actor, what they do, and what they get |
| The domain | The models, how they stitch, and what the graph is expected to hold |
| The agents | Who runs, what each is offered, and what bounds them |
| The work | Projects, task kinds, schedules — how a day or a week actually runs |
| Gaps | Where the story leans on something the product does not provide, and what each needs |

A use case is **not** a tutorial and not a demo script. It is a test of the design, written as if
someone were already using it — which is why its gaps section is the most useful part.

## Adding one

Pick a domain you know well enough to be specific about. Write the stories first, then work backwards
to the models and agents they imply; a use case that starts from the features proves nothing. Where
the story needs something that does not exist, record it as a gap rather than assuming it.

Sample datasets live in [`../datasets/`](../datasets/) and can be referenced from here.
