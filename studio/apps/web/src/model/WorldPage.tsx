/**
 * A World: its Lens (the global model board drawn with only what the World
 * sees: its models' active versions less the types it hides, and the stitches
 * between what is left), a ruled card of what it sees, shows, hides and filters,
 * and the **Filtered on** table: per type it sees, its time and region fields,
 * its condition or its part in the neighbourhood, and how many of its records or
 * edges are in the World, counted by the engine. The owner opens it in Explore,
 * edits it in a modal, or deletes it. `default` is the default World, drawn the
 * same way: it sees every model and filters nothing, and is neither edited nor
 * deleted, as it is not stored.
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
import { whenLower } from "@/app/ago";
import { count, PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { explorePaths } from "@/explore/paths";
import { useEdgeCounts, useRecordCounts } from "@/graphdata/queries";
import { lensBoard } from "./board";
import { describeCondition } from "./conditions";
import { DeleteMenu } from "./DeleteMenu";
import { isNotFound } from "./isNotFound";
import { modelPaths } from "./paths";
import {
	useGlobalModel,
	useGraph,
	useModels,
	useWorld,
	type WorldInfo,
	type WorldSummary,
} from "./queries";
import { WorldDialog } from "./WorldDialog";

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

/** Per type the World sees (the engine's `filters`): its fields, its condition and its part in the neighbourhood. */
function filteredRows(
	world: WorldInfo,
	left: (name: string, kind: "node" | "edge") => string,
): FilteredRow[] {
	// A node type with a geo field is placed by the box.
	const geo = new Set(
		world.lens.models.flatMap((m) =>
			(m.active_version?.node_types ?? [])
				.filter((t) => !!t.geo)
				.map((t) => `${m.name}.${t.name}`),
		),
	);
	const n = world.neighbourhood;
	return world.filters.map(({ type: name, kind, fields: f }) => {
		const [model = "", type = name] = name.split(".");
		const condition = world.conditions[name] as Condition | undefined;
		const seed = n?.seed.type === name;
		const via = n?.via.includes(name) ?? false;
		const time =
			f.time ?? (f.time_start ? `${f.time_start} → ${f.time_end}` : "");
		const area = [f.region, !!world.bbox && geo.has(name) && "box from geo"]
			.filter(Boolean)
			.join(" · ");
		const how = [
			condition && describeCondition(condition),
			seed &&
				`seed${n?.seed.where ? `: ${describeCondition(n.seed.where as Condition)}` : ""}`,
			via && "between members",
		].filter(Boolean);
		return {
			name,
			type,
			kind: `${model} · ${kind}`,
			time: time || NONE,
			area: area || NONE,
			condition: how.join(" · ") || NONE,
			left: left(name, kind),
		};
	});
}

/** An engine date as the card says it, in UTC: `1 Jan 2026`. */
const day = (iso: string) =>
	new Date(iso).toLocaleDateString("en-GB", {
		day: "numeric",
		month: "short",
		year: "numeric",
		timeZone: "UTC",
	});

/** A coordinate as the card says it, with a true minus: `−25`. */
const degree = (n: number) => (n < 0 ? `−${-n}` : `${n}`);

/** `Twitter and Deals`. */
const names = (list: string[]) =>
	new Intl.ListFormat("en-GB", { type: "conjunction" }).format(list);

/** A muted aside after a fact: ` · 2 of 4 models`. */
function Aside({ children }: { children: string }) {
	return <span className="text-muted-foreground"> · {children}</span>;
}

/** What the World sees, shows, hides and filters, as a ruled card beside its Lens. */
function WorldFacts({ graph, world }: { graph: string; world: WorldInfo }) {
	const c = world.counts;
	const n = world.neighbourhood;
	const conditioned = Object.keys(world.conditions);
	const of = useGraph(graph).data?.models;
	const unseen = (useModels(graph).data ?? [])
		.map((m) => m.name)
		.filter((m) => !world.models.includes(m));
	const hides = world.hidden.map((h) => `${h.model}.${h.type}`).join(", ");
	// Why the rest is out of sight: off the neighbourhood's path, or in models it does not see.
	const out = n
		? hides &&
			`not reached through ${n.via.map((v) => v.split(".")[1] ?? v).join(", ")}`
		: unseen.length > 0 &&
			`${names(unseen)} ${unseen.length === 1 ? "is" : "are"} not seen`;
	return (
		<Card
			role="region"
			aria-label="What it shows and hides"
			className="gap-2 p-4"
		>
			<PropertyList labelWidth={120} className="divide-y border-b text-sm">
				<PropertyRow label="Sees" className="py-1.5">
					{world.models.length ? world.models.join(" · ") : "no models"}
					{of !== undefined && (
						// The models named before it, of the Graph's; a seen model with no active version still counts.
						<Aside>{`${world.models.length} of ${count(of, "model")}`}</Aside>
					)}
				</PropertyRow>
				<PropertyRow label="Shows" className="py-1.5">
					{count(c.node_types, "node type")} ·{" "}
					{count(c.edge_types, "edge type")} ·{" "}
					{count(c.stitches, "stitch", "stitches")}
				</PropertyRow>
				<PropertyRow label="Hides" className="py-1.5">
					{hides || "nothing"}
					{out && <Aside>{out}</Aside>}
				</PropertyRow>
				<PropertyRow label="Window" className="py-1.5">
					{world.window_from || world.window_to ? (
						<>
							{`${world.window_from ? day(world.window_from) : "…"} – ${world.window_to ? day(world.window_to) : "…"}`}
							<Aside>UTC</Aside>
						</>
					) : (
						"none"
					)}
				</PropertyRow>
				<PropertyRow label="Box" className="py-1.5">
					{world.bbox
						? `west ${degree(world.bbox[1])} · south ${degree(world.bbox[0])} · east ${degree(world.bbox[3])} · north ${degree(world.bbox[2])}`
						: "none"}
				</PropertyRow>
				{world.regions.length > 0 && (
					<PropertyRow label="Regions" className="py-1.5">
						{world.regions.join(", ")}
					</PropertyRow>
				)}
				<PropertyRow label="Conditions" className="py-1.5">
					{conditioned.length
						? `on ${count(conditioned.length, "type")} · ${conditioned.map((t) => t.split(".")[1]).join(", ")}`
						: "none"}
				</PropertyRow>
				<PropertyRow label="Neighbourhood" className="py-1.5">
					{n
						? `${n.hops} ${n.hops === 1 ? "hop" : "hops"} ${n.direction} from ${n.seed.type}, through ${n.via.join(", ")}`
						: world.id
							? "none: the whole Graph, filtered"
							: "none: the whole Graph"}
				</PropertyRow>
			</PropertyList>
			{world.broken.length > 0 && (
				<p role="alert" className="text-destructive text-sm">
					Filters on {world.broken.join(", ")}, which is gone. Reads in this
					World are refused until it is changed.
				</p>
			)}
			<p className="text-muted-foreground text-sm">
				{n
					? "Its members are found when a read begins, so the World is always current; it stores the rule, never the records."
					: "A World is a subgraph: every read in it, a plan, a board or an agent's, sees only this. An agent reads in a World through its policy."}
			</p>
		</Card>
	);
}

/** Per type the World sees: the fields a filter reads, its condition, and what is left. */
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
				<p className="text-muted-foreground text-sm">It sees no types yet.</p>
			) : (
				<div className="overflow-x-auto">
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

/** A stored World as the edit dialog takes it; null for the default World, which is not stored. */
function stored(w: WorldInfo): WorldSummary | null {
	return w.id && w.updated_at
		? { ...w, id: w.id, updated_at: w.updated_at }
		: null;
}

export function WorldPage() {
	const { graph = "", world: name = "" } = useParams();
	const world = useWorld(graph, name);
	const navigate = useNavigate();
	const [editing, setEditing] = useState(false);
	// The lens: what the World sees, each type named with the engine's count inside it.
	const all = useGlobalModel(graph).data?.models;
	const records = useRecordCounts(graph, name).data;
	const edges = useEdgeCounts(graph, name).data;
	const data = useMemo(
		() =>
			world.data
				? lensBoard(world.data, all ?? [], records ?? [], edges ?? [])
				: null,
		[world.data, all, records, edges],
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
	const own = stored(w);
	return (
		<div className="flex h-full flex-col gap-4 overflow-auto px-6 py-4">
			<PageTitle
				title={
					<span className="flex items-center gap-2.5">
						<Compass aria-hidden className="size-4.5 text-muted-foreground" />
						{own ? name : "Default World"}
					</span>
				}
				badges={
					<Badge variant="outline" size="sm">
						World
					</Badge>
				}
				inline
				lead={
					own
						? [w.description, `changed ${whenLower(own.updated_at)}`]
								.filter(Boolean)
								.join(" · ")
						: "Sees every model and filters nothing."
				}
				actions={
					<>
						<Button size="sm" variant="outline" asChild>
							<Link to={explorePaths.home(graph, name)}>Open in Explore</Link>
						</Button>
						{own && (
							<>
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
									trigger="button"
									onDeleted={() => navigate(modelPaths.world(graph, "default"))}
								/>
							</>
						)}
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
							{data && (
								<ModellerApp
									key={name}
									variant="lens"
									data={data}
									theme="tokens"
								/>
							)}
						</div>
					)}
				</section>
				<WorldFacts graph={graph} world={w} />
			</div>
			<FilteredOn graph={graph} world={w} />
			{editing && own && (
				<WorldDialog
					graph={graph}
					world={own}
					broken={w.broken}
					open={editing}
					onOpenChange={setEditing}
				/>
			)}
		</div>
	);
}
