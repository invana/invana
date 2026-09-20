# Handoff — Studio, after the first browser pass over Skills · Rules · Library

Supersedes [`HANDOFF-skills-next.md`](HANDOFF-skills-next.md), whose four items are all done.
Paste the block below into a fresh session in this repo.

---

Continue the Studio work on branch `skills` (last commit: `358466a0`).

## First: the dev container is a kit version behind

`3ffdcbac` moved the six design-kit deps to `^0.0.29`. The host is on it; **`invana-studio` still has
`0.0.28`**, with a `dist` an earlier session hand-copied in to get past a `LayerSection` import error.
It serves, but it is not what the lockfile says.

```bash
docker restart invana-studio     # `pnpm dev` re-installs on lockfile drift
docker exec invana-studio node -e "console.log(require('./node_modules/@invana/ui/package.json').version)"
```

Do this before believing anything you see in the browser.

## Read first

- [`docs/for-developers/building-studio/graph-detail-page.md`](docs/for-developers/building-studio/graph-detail-page.md)
  — **G42** (picking a plan draws it) and **G43** (a drilled-in drawer's body is the record) are new.
  G40 and G33 are what they finish.
- [`docs/for-developers/modules/skills/features/authoring-a-skill.md`](docs/for-developers/modules/skills/features/authoring-a-skill.md)
  — **SK34** is the Flow tab's composed block. SK15 gained the human-only clause.
- [`docs/for-developers/modules/skills/features/rules.md`](docs/for-developers/modules/skills/features/rules.md)
  — **RU8**: a Project's working rules are a section of its Details tab.
- `studio/src/pages/graphs-detail/shared/TaskDrawer.tsx` — `headerActions` act on the **list**,
  `detailActions` on the **record**. Read `drawerActions` before adding either.
- `studio/src/ui/PanelSection.tsx` — why the hint rides inside the title slot.

## What shipped in this session

Three commits on top of the peer's `e0556ca8`:

| Commit | |
|---|---|
| `2e78b95a` | Three defects the first real browser pass found — and `source_plan_key` finally drawn |
| `d7c43d0d` | A Project reads the rules it inherits; a section title stops being truncated to nothing |
| `358466a0` | The Library's Plans drawer behaves like every other stacked panel |

**The browser pass.** `SkillUsesPlan` had only ever been type-checked. Driving it turned up three
things, all now fixed: a plan whose every row is a person's was refused as *the plan has no steps*
(the envelope only sees `callable` rows, and an empty list is not *no plan*); **`Publish vN` called
`PATCH …/draft`**, so nothing written in Studio could ever be published; and a `PanelSection` hint
that was a sentence squeezed its own title to **zero characters** through the kit's `shrink-0`
`count` slot.

**The Flow tab.** Inlined steps are marked where they sit — a dashed chip in their own band — and a
**Composed** block names each plan once with what it tuned. `GET …/skills/{id}/plan` now returns
`latest_version` per composition, so `v3 exists` is **said** and never acted on (SK32).

**Rules.** A project's Details tab draws the Graph invariants it inherits, dimmed and read-only,
above its own working rules. `RuleParts.tsx` is the row and the form both rule surfaces compose.
6.4 is ✅ for Studio.

**The Plans drawer.** Picking a plan now opens its detail **and** draws its flow: the canvas follows
`&plan=` instead of a second piece of page state. Drilled in, the body is the record alone —
`Draw the DAG` is gone, `Promote a plan…` moved to the list's header, `Export YAML` to the record's,
and the in-body status bar is gone because a status bar belongs to the panel.

## Then, in this order

1. **The design canvas is still not reconciled.** `.design/canvas-govern-agents/nl.py` and `pl.py`
   draw `uses` in a vocabulary nothing ships: `skill:answer-in-nl@7`, a `with:` block,
   `max_clarifications`, a `lens:` per call. What was built is `uses: <key>@<v>` + `uses_args`
   against a plan's `args_schema`. `SkillUsesPlan`, `BindRefusals`, `SkillFlow` and `RulesProject`
   are all drawn **and** built, so the artboards should be regenerated from what exists before the
   next drawing is made. Generators are the source; never hand-edit a `.dc.html`.
2. **`@invana/ui` owes accessible names.** `NavItems` puts `item.name` in a tooltip and gives the
   `<button>` no `aria-label`, so every icon-only `PanelStack` header action — `‹ Back`,
   `+ New skill`, `+ New invariant`, and now `Promote a plan…` and `Export YAML` — has an empty
   accessible name. It is unreachable assistively and untestable by role+name; a Playwright spec has
   to locate these positionally. Needs a design-kit change **plus a release**, like the `lead` slot
   that is already owed (SK27).
3. **The Library panel has no status bar at all** now that Plans stopped drawing its own. Every other
   stacked panel has one in `footer.left` (`SkillsPanel` is the reference). Decide whether Library
   gets one and what it says — the removed one read *Library · Promoted (0) · 9 workflows ·
   authoring: post-MVP*, which repeated the drawer's own count.

## Loose ends

- **`nl-single@1` and `@2` both declare `read_only`.** `a-skill-uses-a-plan.md` § 3 says `@1` stays
  as it was; the seeded rows disagree. Harmless today — `find_by_key` takes the newest — but the doc
  and the seed should be made to agree.
- **The Details tab is a short scroll.** The project drawer splits its height between the tabs and
  the Todos stack, so `Working rules` sits below the fold on a 900px window. It scrolls correctly;
  whether that is the right home is RU8's call to revisit, not a bug.
- **Dev `airways` state**: *Brief the route desk* is now **published v1** (a draft skill's Flow tab
  reads the *published* version's plan, so publishing was the only way to see it). The rules created
  while testing RU8 were deleted — the Graph has none, as found. The three clutter skills the last
  handoff named are still there.
- **`HANDOFF-*.md` are untracked scratch.** Four of them now. Prune when the branch lands.

## Rules that bit this session

- **The host resolved `@invana/ui` through a hand-made symlink into `~/Projects/invana/design-kit`.**
  `pnpm build`, `check-types` and `lint` were all green against code that did not exist in the
  published kit; only the container caught it. `3ffdcbac` replaced that symlink with the
  `INVANA_DESIGN_KIT` hatch, so a green build means something again — but **a green host build is
  not evidence the kit ships what Studio imports** whenever a hatch is open.
- **A drawer never draws a status bar.** `TaskDrawer`'s own docstring says so; `Plans` had one
  anyway, inside one drawer of three.
- **`engine/tests/golden/*` is shared state.** `uv run python -m tests.golden.update` rewrites all
  three from the whole tree. Regenerate, then `git diff --numstat engine/tests/golden/` and
  `git checkout --` anything that is not yours.
- **Another session works this branch.** It committed `3ffdcbac`, `71438f08` and `e0556ca8` while
  this one ran, and `71438f08` swept in an edit of mine to `docs/for-developers/the-screens.md`.
  Check `git diff` on every shared file before staging, in both directions.
- **Never commit without being asked**, and an earlier "commit" does not authorise a later one.

## Design

Canvas: <https://claude.ai/artifact/VrdrR5iKGfqsjhCouQDTbc> (v18) — pages *Skills · Bindings ·
Usage · Rules*. Generators in `.design/canvas-govern-agents/`; `_sk.py` holds the canon. Item 1 above
is the outstanding work on it.
