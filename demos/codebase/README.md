# Codebase

The apps and packages of your workspaces, what depends on what and the third-party packages they use, as a graph. Nothing is fetched:
[`prepare.py`](prepare.py) reads the `package.json` files you already have and writes the files Invana loads.

## At a glance

| | |
|---|---|
| Shows | How the workspaces of one codebase depend on each other and on third-party packages: what a change reaches, who uses a library, and which dependencies are local links |
| Needs | The dev stack running and you signed in ([CONTRIBUTING](../../CONTRIBUTING.md)), a Cypher graph database, the workspaces checked out |
| Size | 737 records as of 2026-12-08, for Studio, design-kit and canvas: 3 workspaces, 38 packages, 127 third-party packages, 38 membership edges, 190 dependency edges and 341 uses edges. It grows with every code change |
| Source | The `package.json` of each app and package, and each workspace's `pnpm-workspace.yaml` |
| Licence | Yours: it is your own code |

## What you end up with

```mermaid
flowchart LR
    P[package] -->|in_workspace| W[workspace]
    P -->|depends_on| Q[package]
    P -->|uses| X[external]
```

## Contents

| Path | What it is | Format |
|---|---|---|
| [`model/codebase.linkml.yaml`](model/codebase.linkml.yaml) | The model `Codebase`: 3 node types, 3 edge types | LinkML |
| [`prepare.py`](prepare.py) | Reads the workspaces and writes `data/` | Python, standard library only |
| `data/` | Written by `prepare.py`, not committed: one CSV per type | CSV |

| Type | Kind | Key | Properties |
|---|---|---|---|
| `workspace` | node | `name` | `package_manager` |
| `package` | node | `name` | `kind` (`app` or `package`), `version`, `path`, `private`, `workspace` |
| `external` | node | `name` | `ecosystem` |
| `in_workspace` | edge, package to workspace | none | none |
| `depends_on` | edge, package to package | none | `scope`, `range`, `link_kind` |
| `uses` | edge, package to external | none | `scope`, `range` |

- A package of the workspaces is a `package`; a name no workspace holds is an `external`. Only what a package declares
  is read, never what a third-party package pulls in.
- `link_kind` is `workspace` for a `workspace:` dependency, `link` for a `link:` or `file:` path or an override that
  points at one, and `published` for a registry version.
- A package has one edge to another package or to an external, however many scopes name it. The first of `dependencies`, `peerDependencies`,
  `devDependencies` is the one the edge keeps.

## Prepare

By default it reads this repository's Studio workspace and any `design-kit` and `canvas` checkout beside this
repository. Add a workspace with `--workspace NAME=PATH`, as often as you need:

```bash
python3 demos/codebase/prepare.py
python3 demos/codebase/prepare.py --workspace another=../another-repo/studio
```

## Load

1. Start the stack and sign in, as in [CONTRIBUTING](../../CONTRIBUTING.md#quick-start).
2. Create a Graph for it. It shares nothing with the other demos.
3. In Studio, open **Models** on the Graph, import `demos/codebase/model/codebase.linkml.yaml` as LinkML, then
   **Publish** it. A load refuses an unpublished model.
4. Load the records, nodes first:

   ```bash
   uv run --directory engine invana loads create <you>/<graph> ../demos/codebase/data --model Codebase --run --yes
   ```

Run `prepare.py` and load again after a dependency changes. The data is rebuilt whole from the files, so clear the
Graph's data first when a package or dependency was removed.

## Try it

Every package a change to `@invana/ui` reaches, however many steps away:

```cypher
MATCH (p:package)-[:depends_on*1..]->(:package {name: '@invana/ui'})
RETURN DISTINCT p.name, p.workspace ORDER BY p.workspace, p.name
```

Everything one package uses, and who uses a library:

```cypher
MATCH (p:package {name: '@invana/canvas-react'})-[u:uses]->(x:external) RETURN x.name, u.scope, u.range ORDER BY x.name
MATCH (p:package)-[:uses]->(:external {name: 'pixi.js'}) RETURN p.name, p.workspace
```

The dependencies that are local links, the ones to revert before a commit:

```cypher
MATCH (a:package)-[d:depends_on {link_kind: 'link'}]->(b:package)
RETURN a.name, b.name, d.range ORDER BY a.name
```

## Attribution and licence

The model and `prepare.py` are Invana's own. The data is your own code's dependency names and ranges.
