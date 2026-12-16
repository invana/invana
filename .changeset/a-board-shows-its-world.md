---
"invana": minor
"studio": minor
---

A board shows the World it reads in, read-only, and the header no longer carries one.

The World chip in a board's header names the board's World and opens what it sees: its models, the types it leaves out, its time window, its place on a small map of the real world, its conditions and its neighbourhood, with what the engine counted in it. A broken World, or a neighbourhood past its cap, says so first; its link opens the World in Model. A board keeps the World it was made in; to read in another, make a new board there. `PATCH …/boards/{board}` retitles only.

The header's World picker is gone from Explore too. With no board open, Explore's empty page names the World a new board starts in, and that name is the picker; a drawn type and the assistant's next board read it. The Boards explorer lists every World's boards, each opening in its own World, and a board outside the default World names it beside its time.
