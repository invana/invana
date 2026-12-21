<!-- Fill every section; write "n/a — why" instead of deleting one. Standard: the invana-sdlc `pr-authoring` skill.
     Title: a conventional commit (`feat(studio): …`). Say what changed, never which project it belongs to. -->

## Summary

<!-- One or two lines: what this PR does and why. Stacked? Say the merge order first ("Merge #N first"). -->

## Spec

<!-- The spec this implements (rule 0): its path in the spec docs repo and the story IDs, e.g.
specs/products/model/spec.md · MD-TM-3. "n/a — why" for chores and fixes without one. -->

## Type

- [ ] `feat` — New feature
- [ ] `fix` — Bug fix
- [ ] `docs` — Documentation
- [ ] `refactor` — Code restructure (no behavior change)
- [ ] `test` — Tests
- [ ] `chore` — Maintenance
- [ ] `perf` — Performance improvement

## Changes

| Area | Change |
|---|---|
| Engine |  |
| Studio |  |
| Connectors |  |

## Data and API

<!-- Migrations (and how they roll back), endpoints added / changed / removed, stored metrics (rule 13).
A breaking API change is marked `!` in the title. "n/a — none". -->

## Dependencies

<!-- design-kit and canvas versions bumped or required (Studio pins canvas exactly), new third-party packages. -->

## Impact

<!-- What else could break: other Studio screens and flows, connectors, the e2e stack, deployments. -->

## Testing

- [ ] Engine tests (`make engine-test`, against real graph databases — rule 7)
- [ ] Connector tests (`make connectors-test`), when a connector changed
- [ ] Studio tests (`make studio-test`)
- [ ] e2e (`make e2e-up` + Playwright) for user-visible flows
- [ ] Manual check (what)

## Checklist

- [ ] Commit messages follow [conventional commits](https://www.conventionalcommits.org/)
- [ ] Linting passes (`make lint`)
- [ ] Changeset added (every user-facing change — rule 8)
- [ ] Docs updated (if applicable)

## Screenshots

<!-- For anything a user sees: before / after. -->

## Related

<!-- Issues and PRs: Fixes #123, Relates to #456; stacked or companion PRs in canvas / design-kit. -->

## Not in this PR

<!-- Follow-ups and known gaps. -->
