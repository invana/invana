---
"invana": minor
---

There are now three roles: analyst, modeller and admin. Each user has one. `member` is renamed `analyst`, and `invana users create --role` and `invana users set-role` replace `--admin`.

Everything Invana can do with a connection is a tool, with one switch per role. A graph's tools are read the schema, browse nodes and run a query plan, which every role may use, plus profile the data, list indexes and change indexes, which start with modellers and admins. Email's read tools and Tavily's start with every role; GitHub's and Gitea's read tools too, as their servers mark them. Any other MCP server's tools, and every write, start with no role. A destructive tool is for admins at most.

The engine checks every call against the caller's role: a method that isn't a tool, such as a raw query, can't be called at all. A feature checks every tool it needs before it starts, so it never stops half way. Studio's Tools tab is now on every connection. It shows a switch per role, Back to the defaults, and a row that opens to what each tool covers and which features use it; anyone whose role allows a tool may Try it. Studio hides drift, the draft check and suggested anchors from analysts.

Modellers can now publish and repair models. The Tools tab says who last changed a connection's switches, and when. A connection's raw schema, like its node and neighbour reads, is now an admin-only diagnostic; everyone else reads a graph through a World.

Modellers now build models too: they create and edit drafts, adopt indexes, and declare, change and delete stitches. Deleting a model, and Worlds and guardrails (which act as access), stay with admins.
