/**
 * A World: its Lens (the global model board drawn with only what the World
 * sees: its models' active versions less the types it hides, and the stitches
 * between what is left), a card of what it sees, shows, hides and filters, and
 * the **Filtered on** table: per filtered type, its time and region fields, its
 * condition or its part in the neighbourhood, and how many of its records or
 * edges are in the World, counted by the engine. The owner opens it in Explore,
 * edits it in a modal, or deletes it. `default` is the default World: it sees
 * every model and filters nothing.
 */

import { ModellerApp } from "@invana/canvas-ui";
import type { Condition } from "@invana/forms";
import {
	Badge,
	Button,
	Card,
	EmptyState,
	PropertyList,
	PropertyRow,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Compass, Pencil } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { explorePaths } from "@/explore/paths";
import { useEdgeCounts, useRecordCounts } from "@/graphdata/queries";
import { globalBoard } from "./board";
import { describeCondition } from "./conditions";
import { DeleteMenu } from "./DeleteMenu";
import { when } from "./Health";
import { isNotFound } from "./isNotFound";
import { modelPaths } from "./paths";
import { useWorld, useWorlds, type WorldInfo } from "./queries";
import { WorldDialog } from "./WorldDialog";

/** New World. */
function NewWorldButton({ graph }: { graph: string }) {
	const [open, setOpen] = useState(false);
	return (
		<>
			<Button size="sm" onClick={() => setOpen(true)}>
				New World
			</Button>
			{open && <WorldDialog graph={graph} open={open} onOpenChange={setOpen} />}
		</>
	);
}

/** One row of the Filtered on table: a type the World filters, how, and how many of its records are left. */
interface FilteredRow {
	name: string; // Model.type
	type: string;
	kind: string;
	time: string;
	area: string;
	condition: string;
	left: string;
}

const NONE = "—";

/** Per type the World shows and filters: its fields, its condition and its part in the neighbourhood. */
function filteredRows(
	world: WorldInfo,
	left: (name: string, kind: "node" | "edge") => string,
): FilteredRow[] {
	const fields = new Map(world.filters.map((f) => [f.type, f.fields]));
	const n = world.neighbourhood;
	return world.lens.models.flatMap((m) => {
		const version = m.active_version;
		const types = [
			...(version?.node_types ?? []).map((t) => ({
				t,
				kind: "node" as const,
				placed: !!t.geo && !!world.bbox,
			})),
			...(version?.edge_types ?? []).map((t) => ({
				t,
				kind: "edge" as const,
				placed: false,
			})),
		];
		return types.flatMap(({ t, kind, placed }) => {
			const name = `${m.name}.${t.name}`;
			const f = fields.get(name) ?? {};
			const condition = world.conditions[name] as Condition | undefined;
			const seed = n?.seed.type === name;
			const via = n?.via.includes(name) ?? false;
			const time =
				f.time ?? (f.time_start ? `${f.time_start} → ${f.time_end}` : "");
			const area = [f.region, placed && "box from geo"]
				.filter(Boolean)
				.join(" · ");
			const how = [
				condition && describeCondition(condition),
				seed &&
					`seed${n?.seed.where ? `: ${describeCondition(n.seed.where as Condition)}` : ""}`,
				via && "between members",
			].filter(Boolean);
			if (!time && !area && how.length === 0) return [];
			return [
				{
					name,
					type: t.name,
					kind: `${m.name} · ${kind}`,
					time: time || NONE,
					area: area || NONE,
					condition: how.join(" · ") || NONE,
					left: left(name, kind),
				},
			];
		});
	});
}

/** What the World sees, shows, hides and filters, as one card beside its Lens. */
function WorldFacts({ world }: { world: WorldInfo }) {
	const c = world.counts;
	const n = world.neighbourhood;
	const conditioned = Object.keys(world.conditions);
	return (
		<Card
			role="region"
			aria-label="What it shows and hides"
			className="gap-2 p-4"
		>
			<PropertyList labelWidth={120}>
				<PropertyRow label="Sees">
					{world.models.length ? world.models.join(" · ") : "no models"}
				</PropertyRow>
				<PropertyRow label="Shows">
					{count(c.node_types, "node type")} ·{" "}
					{count(c.edge_types, "edge type")} ·{" "}
					{count(c.stitches, "stitch", "stitches")}
				</PropertyRow>
				<PropertyRow label="Hides">
					{world.hidden.length
						? world.hidden.map((h) => `${h.model}.${h.type}`).join(", ")
						: "nothing"}
				</PropertyRow>
				<PropertyRow label="Window">
					{world.window_from || world.window_to
						? `${world.window_from?.slice(0, 10) ?? "…"} – ${world.window_to?.slice(0, 10) ?? "…"} · UTC`
						: "none"}
				</PropertyRow>
				<PropertyRow label="Box">
					{world.bbox
						? `south ${world.bbox[0]} · west ${world.bbox[1]} · north ${world.bbox[2]} · east ${world.bbox[3]}`
						: "none"}
				</PropertyRow>
				{world.regions.length > 0 && (
					<PropertyRow label="Regions">{world.regions.join(", ")}</PropertyRow>
				)}
				<PropertyRow label="Conditions">
					{conditioned.length
						? `on ${count(conditioned.length, "type")} · ${conditioned.map((t) => t.split(".")[1]).join(", ")}`
						: "none"}
				</PropertyRow>
				<PropertyRow label="Neighbourhood">
					{n
						? `${n.hops} ${n.hops === 1 ? "hop" : "hops"} ${n.direction} from ${n.seed.type}, through ${n.via.join(", ")}`
						: "none: the whole Graph, filtered"}
				</PropertyRow>
			</PropertyList>
			{world.broken.length > 0 && (
				<p role="alert" className="text-destructive text-sm">
					Filters on {world.broken.join(", ")}, which is gone. Reads in this
					World are refused until it is changed.
				</p>
			)}
			<p className="text-muted-foreground text-sm">
				A World is a subgraph: every read in it, a plan, a board or an agent's,
				sees only this.
			</p>
		</Card>
	);
}

/** Per type the World filters: the fields a filter reads, its condition, and what is left. */
function FilteredOn({ graph, world }: { graph: string; world: WorldInfo }) {
	const inside = useRecordCounts(graph, world.name);
	const all = useRecordCounts(graph);
	const edgesInside = useEdgeCounts(graph, world.name);
	const edgesAll = useEdgeCounts(graph, "default");
	const counted = (
		rows: { model: string; type: string; count: number }[] | undefined,
	) => new Map((rows ?? []).map((r) => [`${r.model}.${r.type}`, r.count]));
	const nodes = [counted(inside.data), counted(all.data)];
	const edges = [counted(edgesInside.data), counted(edgesAll.data)];
	const left = (name: string, kind: "node" | "edge") => {
		const [here, every] = kind === "node" ? nodes : edges;
		const n = here.get(name);
		const of = every.get(name);
		if (n === undefined) return "…";
		return of === undefined
			? n.toLocaleString()
			: `${n.toLocaleString()} of ${of.toLocaleString()}`;
	};
	const rows = filteredRows(world, left);
	return (
		<section aria-label="Filtered on" className="flex flex-col gap-2">
			<div className="flex items-center gap-2">
				<span className="font-semibold">Filtered on</span>
				<span className="text-muted-foreground text-sm">
					per type: the fields a filter reads and its condition, and what is
					left
				</span>
			</div>
			{rows.length === 0 ? (
				<p className="text-muted-foreground text-sm">
					Nothing is filtered: every type it shows reads whole.
				</p>
			) : (
				<div className="overflow-x-auto border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Type</TableHead>
								<TableHead>Time</TableHead>
								<TableHead>Region · box</TableHead>
								<TableHead>Condition</TableHead>
								<TableHead className="text-right">In this World</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{rows.map((r) => (
								<TableRow key={r.name}>
									<TableCell>
										<span className="font-semibold">{r.type}</span>{" "}
										<span className="text-muted-foreground text-sm">
											{r.kind}
										</span>
									</TableCell>
									<TableCell>{r.time}</TableCell>
									<TableCell>{r.area}</TableCell>
									<TableCell>
										<code className="font-mono text-sm">{r.condition}</code>
									</TableCell>
									<TableCell className="text-right">{r.left}</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			)}
		</section>
	);
}

/** The default World: what it is. The tree column lists the Worlds. */
function DefaultWorldPage({ graph }: { graph: string }) {
	const worlds = useWorlds(graph);
	const title = (
		<div className="px-6 pt-5">
			<PageTitle
				title="Default World"
				lead="Sees every model and filters nothing."
				actions={<NewWorldButton graph={graph} />}
			/>
		</div>
	);
	if (worlds.isPending)
		return (
			<div className="flex h-full flex-col">
				{title}
				<Loading />
			</div>
		);
	if (worlds.isError)
		return (
			<div className="flex h-full flex-col">
				{title}
				<div className="p-6">
					<ErrorAlert
						error={worlds.error}
						onRetry={() => void worlds.refetch()}
					/>
				</div>
			</div>
		);
	return (
		<div className="flex h-full flex-col overflow-auto">
			{title}
			<div className="flex justify-center p-6">
				<Card
					role="region"
					aria-label="World default"
					className="h-fit w-full max-w-xl gap-4 p-4 text-sm"
				>
					<div className="flex flex-col gap-1">
						<span className="font-semibold">Default</span>
						<p className="text-muted-foreground">
							Sees every model and filters nothing.
						</p>
					</div>
				</Card>
			</div>
		</div>
	);
}

export function WorldPage() {
	const { graph = "", world: name = "" } = useParams();
	return name === "default" ? (
		<DefaultWorldPage graph={graph} />
	) : (
		<StoredWorldPage graph={graph} name={name} />
	);
}

function StoredWorldPage({ graph, name }: { graph: string; name: string }) {
	const world = useWorld(graph, name);
	const navigate = useNavigate();
	const [editing, setEditing] = useState(false);
	const lens = world.data?.lens;
	const data = useMemo(
		() => globalBoard(lens?.models ?? [], lens?.stitches ?? []),
		[lens],
	);

	if (world.isPending) return <Loading />;
	if (world.isError)
		return isNotFound(world.error) ? (
			<NotFound
				thing="World"
				backTo={modelPaths.world(graph, "default")}
				backLabel="Default World"
			/>
		) : (
			<div className="p-6">
				<ErrorAlert error={world.error} onRetry={() => void world.refetch()} />
			</div>
		);

	const w = world.data;
	return (
		<div className="flex h-full flex-col gap-4 overflow-auto px-6 py-4">
			<PageTitle
				title={
					<span className="flex items-center gap-2.5">
						<Compass aria-hidden className="size-4.5 text-muted-foreground" />
						{name}
						<Badge variant="outline" size="sm">
							World
						</Badge>
					</span>
				}
				lead={[w.description, `changed ${when(w.updated_at)}`]
					.filter(Boolean)
					.join(" · ")}
				actions={
					<>
						<Button size="sm" variant="outline" asChild>
							<Link to={explorePaths.home(graph, name)}>Open in Explore</Link>
						</Button>
						<Button
							size="sm"
							variant="outline"
							onClick={() => setEditing(true)}
						>
							<Pencil /> Edit World
						</Button>
						<DeleteMenu
							graph={graph}
							target={{ kind: "world", name }}
							onDeleted={() => navigate(modelPaths.world(graph, "default"))}
						/>
					</>
				}
			/>
			<div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_440px]">
				<section
					aria-label="The Lens"
					className="flex h-[440px] flex-col overflow-hidden rounded-control border bg-background"
				>
					<div className="flex items-center gap-2 border-b px-4 py-2.5">
						<span className="font-semibold">Lens</span>
						<span className="text-muted-foreground text-sm">
							what this World sees of the models
						</span>
					</div>
					{w.counts.models === 0 ? (
						<div className="flex h-full items-center justify-center p-6">
							<EmptyState
								title="This World sees nothing yet"
								description="Pick the models it sees, and the types it hides."
							/>
						</div>
					) : (
						<div className="relative min-h-0 flex-1">
							<ModellerApp key={name} data={data} theme="tokens" />
						</div>
					)}
				</section>
				<WorldFacts world={w} />
			</div>
			<FilteredOn graph={graph} world={w} />
			{editing && (
				<WorldDialog
					graph={graph}
					world={w}
					open={editing}
					onOpenChange={setEditing}
				/>
			)}
		</div>
	);
}
