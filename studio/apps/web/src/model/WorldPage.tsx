/**
 * A World with its Lens: the global model board drawn with only what the
 * World sees (its models' active versions less the types it hides, and the
 * stitches between what is left), and a card of what it shows and hides.
 * Admins edit the World in a modal, or delete it.
 */
import { SchemaBoard } from "@invana/canvas-ui";
import { Badge, Button, Card, EmptyState, Eyebrow, Spinner } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useAuth } from "@invana-studio/auth";
import { Pencil, Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router";
import { globalBoard, hueOf } from "./board";
import { modelPaths } from "./paths";
import { useWorld, useWorldEdit, type WorldInfo } from "./queries";
import { WorldDialog } from "./WorldDialog";

const plural = (n: number, one: string, many = `${one}s`) =>
	`${n} ${n === 1 ? one : many}`;

function WorldCard({
	graph,
	world,
	onEdit,
}: {
	graph: string;
	world: WorldInfo;
	onEdit: () => void;
}) {
	const { user } = useAuth();
	const navigate = useNavigate();
	const edit = useWorldEdit(graph);
	const c = world.counts;
	return (
		<Card
			role="region"
			aria-label={`World ${world.name}`}
			className="absolute top-3 right-3 z-10 w-80 gap-0 p-0 shadow-lg"
		>
			<div className="flex h-control-lg items-center gap-2 border-b px-3">
				<span className="flex-1 truncate font-semibold">{world.name}</span>
				<span className="text-muted-foreground text-sm">World</span>
				{user?.role === "admin" && (
					<>
						<Button
							variant="ghost"
							size="icon-xs"
							aria-label="Edit World"
							onClick={onEdit}
						>
							<Pencil />
						</Button>
						<Button
							variant="ghost"
							size="icon-xs"
							aria-label="Delete World"
							disabled={edit.isPending}
							onClick={() =>
								edit.mutate(
									{ op: "delete", world: world.name },
									{ onSuccess: () => navigate(modelPaths.global(graph)) },
								)
							}
						>
							<Trash2 />
						</Button>
					</>
				)}
			</div>
			<div className="flex flex-col gap-3 p-3 text-sm">
				{world.description && (
					<p className="text-muted-foreground">{world.description}</p>
				)}
				<dl className="grid grid-cols-[96px_1fr] gap-y-1.5">
					<dt className="text-muted-foreground">Sees</dt>
					<dd className="flex flex-wrap gap-1.5">
						{world.models.length === 0 && "no models"}
						{world.models.map((m) => (
							<span key={m} className="flex items-center gap-1">
								<span
									aria-hidden
									className="size-2 rounded-full"
									style={{ background: `var(--color-data-${hueOf(m)})` }}
								/>
								{m}
							</span>
						))}
					</dd>
					<dt className="text-muted-foreground">Shows</dt>
					<dd>
						{plural(c.node_types, "node type")} ·{" "}
						{plural(c.edge_types, "edge type")} ·{" "}
						{plural(c.stitches, "stitch", "stitches")}
					</dd>
					<dt className="text-muted-foreground">Hides</dt>
					<dd>
						{plural(c.hidden_node_types, "node type")} ·{" "}
						{plural(c.hidden_edge_types, "edge type")} ·{" "}
						{plural(c.hidden_stitches, "stitch", "stitches")}
					</dd>
					{(world.window_from || world.window_to) && (
						<>
							<dt className="text-muted-foreground">Window</dt>
							<dd>
								{world.window_from?.slice(0, 10) ?? "…"} to{" "}
								{world.window_to?.slice(0, 10) ?? "…"} (UTC)
							</dd>
						</>
					)}
					{world.bbox && (
						<>
							<dt className="text-muted-foreground">Box</dt>
							<dd>
								{world.bbox[0]}°…{world.bbox[2]}° lat · {world.bbox[1]}°…
								{world.bbox[3]}° lon
							</dd>
						</>
					)}
					{world.regions.length > 0 && (
						<>
							<dt className="text-muted-foreground">Regions</dt>
							<dd>{world.regions.join(", ")}</dd>
						</>
					)}
				</dl>
				{world.broken.length > 0 && (
					<p role="alert" className="text-destructive">
						Filters on {world.broken.join(", ")}, which is gone. Reads in this
						World are refused until its fields are picked again.
					</p>
				)}
				{(world.window_from ||
					world.window_to ||
					world.bbox ||
					world.regions.length > 0) && (
					<div className="flex flex-col gap-1">
						<Eyebrow>Filtered on</Eyebrow>
						<ul className="flex flex-col gap-1">
							{world.filters.map((f) => {
								const on = Object.entries(f.fields)
									.map(([field, prop]) => `${field}: ${prop}`)
									.join(" · ");
								return (
									<li key={f.type} className="flex flex-col">
										<span className="flex items-center gap-2">
											<span className="flex-1 truncate">{f.type}</span>
											{!on && (
												<Badge variant="outline" tone="muted">
													not filtered
												</Badge>
											)}
										</span>
										{on && <span className="text-muted-foreground">{on}</span>}
									</li>
								);
							})}
						</ul>
					</div>
				)}
				{world.hidden.length > 0 && (
					<div className="flex flex-col gap-1">
						<Eyebrow>Hidden types</Eyebrow>
						<ul className="flex flex-col gap-1">
							{world.hidden.map((h) => (
								<li
									key={`${h.model}.${h.type}`}
									className="flex items-center gap-2"
								>
									<span className="flex-1">
										{h.model}.{h.type}
									</span>
									<Badge variant="outline" tone="muted">
										{h.kind} type
									</Badge>
								</li>
							))}
						</ul>
					</div>
				)}
				{edit.error && (
					<p role="alert" className="text-destructive">
						{problemMessage(edit.error)}
					</p>
				)}
			</div>
		</Card>
	);
}

export function WorldPage() {
	const { graph = "", world: name = "" } = useParams();
	const world = useWorld(graph, name);
	const [editing, setEditing] = useState(false);
	const lens = world.data?.lens;
	const data = useMemo(
		() => globalBoard(lens?.models ?? [], lens?.stitches ?? []),
		[lens],
	);

	if (world.isPending)
		return (
			<div className="flex h-full items-center justify-center">
				<Spinner />
			</div>
		);
	if (world.isError)
		return (
			<p role="alert" className="p-6 text-destructive">
				{problemMessage(world.error)}
			</p>
		);

	const c = world.data.counts;
	return (
		<div className="relative h-full">
			{c.models === 0 ? (
				<div className="flex h-full items-center justify-center p-6">
					<EmptyState
						title="This World sees nothing yet"
						description="Pick the models it sees, and the types it hides."
					/>
				</div>
			) : (
				<SchemaBoard
					key={name}
					data={data}
					title={`${world.data.name} · ${plural(c.models, "model")} · ${plural(c.node_types, "node type")} · ${plural(c.edge_types, "edge type")}`}
					theme="tokens"
				/>
			)}
			<WorldCard
				graph={graph}
				world={world.data}
				onEdit={() => setEditing(true)}
			/>
			{editing && (
				<WorldDialog
					graph={graph}
					world={world.data}
					open={editing}
					onOpenChange={setEditing}
				/>
			)}
		</div>
	);
}
