---
"invana": minor
---

Each World now has a list of who may use it: roles, and people whatever their role. Admins use every World. A new World lists no one, so only admins use it until it is granted. Each Graph's default World is granted to analysts and modellers, and an admin can narrow it. Someone who has not been granted a World is refused every read in it (plans, explain, raw reads, Records) with `world.denied`, and each refusal is recorded in the access record with its Graph and World. The Worlds list and the query log show only the Worlds the caller may use. In Studio, **Who may use it** opens from a World's card. The Worlds view opens on the default World, which shows who may use it and the Worlds you may open. The same is `PUT …/worlds/{world}/access` (`default` for the default World) and `GET /api/users` for finding people.
