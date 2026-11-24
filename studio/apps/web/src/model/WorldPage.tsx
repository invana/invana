/**
 * A World with its Lens: the global model board drawn with only what the
 * World sees (its models' active versions less the types it hides, and the
 * stitches between what is left), and a card of what it shows and hides.
 * Admins edit the World in a modal, set who may use it in another, or
 * delete it. `default` is the default World: it sees every model and filters
 * nothing, so its page holds who may use it and the Worlds to open.
 */
import { SchemaBoard } from "@invana/canvas-ui";
import { Badge, Button, Card, EmptyState, Eyebrow, Spinner } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useRole } from "@invana-studio/auth";
import { Pencil, Plus, Trash2, Users } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { globalBoard, hueOf } from "./board";
import { modelPaths } from "./paths";
import {
	useWorld,
	useWorldEdit,
	useWorlds,
	type WorldAccess,
	type WorldInfo,
} from "./queries";
import { accessLine, WhoMayUseDialog } from "./WhoMayUseDialog";
import { WorldDialog } from "./WorldDialog";

const plural = (n: number, one: string, many = `${one}s`) =>
	`${n} ${n === 1 ? one : many}`;

function WorldCard({
	graph,
	world,
	onEdit,
	onAccess,
}: {
	graph: string;
	world: WorldInfo;
	onEdit: () => void;
	onAccess: () => void;
}) {
	const { isAdmin } = useRole();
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
				{isAdmin && (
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
							aria-label="Who may use it"
							onClick={onAccess}
						>
							<Users />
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
					{world.access && (
						<>
							<dt className="text-muted-foreground">Who may use it</dt>
							<dd>{accessLine(world.access)}</dd>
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

/** Who may use a World: a line, and for admins the button that opens the modal. */
function AccessRow({
	graph,
	world,
	access,
}: {
	graph: string;
	world: string;
	access: WorldAccess;
}) {
	const [open, setOpen] = useState(false);
	return (
		<div className="flex items-center gap-2">
			<span className="flex-1">{accessLine(access)}</span>
			<Button variant="outline" size="sm" onClick={() => setOpen(true)}>
				<Users /> Who may use it
			</Button>
			{open && (
				<WhoMayUseDialog
					graph={graph}
					world={world}
					access={access}
					open={open}
					onOpenChange={setOpen}
				/>
			)}
		</div>
	);
}

/** The default World: what it is, who may use it (admins), and the Worlds the caller may open. */
function DefaultWorldPage({ graph }: { graph: string }) {
	const { isAdmin } = useRole();
	const worlds = useWorlds(graph);
	const [adding, setAdding] = useState(false);
	if (worlds.isPending)
		return (
			<div className="flex h-full items-center justify-center">
				<Spinner />
			</div>
		);
	if (worlds.isError)
		return (
			<p role="alert" className="p-6 text-destructive">
				{problemMessage(worlds.error)}
			</p>
		);
	const { default_access, can_use_default } = worlds.data;
	return (
		<div className="flex h-full justify-center overflow-auto p-6">
			<Card
				role="region"
				aria-label="World default"
				className="h-fit w-full max-w-xl gap-4 p-4 text-sm"
			>
				<div className="flex flex-col gap-1">
					<span className="font-semibold">Default</span>
					<p className="text-muted-foreground">
						Sees every model and filters nothing; the guardrails still apply.
						{can_use_default ? "" : " You may not use it."}
					</p>
				</div>
				{default_access && (
					<div className="flex flex-col gap-1.5">
						<Eyebrow>Who may use it</Eyebrow>
						<AccessRow graph={graph} world="default" access={default_access} />
					</div>
				)}
				<div className="flex flex-col gap-1.5">
					<div className="flex items-center gap-2">
						<Eyebrow className="flex-1">Worlds</Eyebrow>
						{isAdmin && (
							<Button variant="ghost" size="sm" onClick={() => setAdding(true)}>
								<Plus /> New World
							</Button>
						)}
					</div>
					{worlds.data.worlds.length === 0 ? (
						<p className="text-muted-foreground">
							{isAdmin ? "No Worlds yet." : "No World is granted to you."}
						</p>
					) : (
						<ul className="flex flex-col gap-1">
							{worlds.data.worlds.map((w) => (
								<li key={w.id} className="flex items-center gap-2">
									<Link
										className="flex-1 truncate underline-offset-4 hover:underline"
										to={modelPaths.world(graph, w.name)}
									>
										{w.name}
									</Link>
									{w.access && (
										<span className="text-muted-foreground">
											{accessLine(w.access)}
										</span>
									)}
								</li>
							))}
						</ul>
					)}
				</div>
			</Card>
			{adding && (
				<WorldDialog graph={graph} open={adding} onOpenChange={setAdding} />
			)}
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
	const [editing, setEditing] = useState(false);
	const [granting, setGranting] = useState(false);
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
				onAccess={() => setGranting(true)}
			/>
			{granting && world.data.access && (
				<WhoMayUseDialog
					graph={graph}
					world={world.data.name}
					access={world.data.access}
					open={granting}
					onOpenChange={setGranting}
				/>
			)}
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
