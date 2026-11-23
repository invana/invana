/**
 * The Model product's left section: the open Graph (and a switch to another),
 * the global model, the Stitches and Guardrails pages, the Database page with the Graph's drift count, and every
 * model with its version state and drift count, and the Graph's Worlds. Modellers and
 * admins add a model from here, admins a World.
 */
import { Badge, Button, cn, Eyebrow, Spinner } from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import {
	Cable,
	ChevronsUpDown,
	Database,
	Globe,
	Network,
	Plus,
	ShieldCheck,
} from "lucide-react";
import { useState } from "react";
import { Link, NavLink, useParams } from "react-router";
import { hueOf } from "./board";
import { NewModelDialog } from "./NewModelDialog";
import { modelPaths } from "./paths";
import { type ModelSummary, useGraph, useModels, useWorlds } from "./queries";
import { WorldDialog } from "./WorldDialog";

const row =
	"flex h-control-sm items-center gap-2 rounded-control px-2 text-foreground hover:bg-accent";
const active = "bg-accent shadow-[inset_2px_0_0_var(--color-primary)]";

function versionState(m: ModelSummary): { text: string; tone: string } {
	if (m.draft && m.active)
		return { text: `v${m.active} · v${m.draft} draft`, tone: "text-warning" };
	if (m.draft) return { text: `v${m.draft} draft`, tone: "text-warning" };
	return { text: `v${m.active}`, tone: "text-muted-foreground" };
}

export function ModelNav() {
	const { graph = "" } = useParams();
	const { isAdmin, canModel } = useRole();
	const models = useModels(graph);
	const drift = useGraph(graph).data?.drift;
	const worlds = useWorlds(graph);
	const [adding, setAdding] = useState(false);
	const [addingWorld, setAddingWorld] = useState(false);

	return (
		<div className="flex h-full flex-col gap-4 p-2.5">
			<Link
				to={modelPaths.graphs}
				className="flex h-control-md items-center gap-2 rounded-control border bg-card px-2"
				title="Switch Graph"
			>
				<span className="flex-1 truncate font-semibold">{graph}</span>
				<span className="text-muted-foreground text-xs">Graph</span>
				<ChevronsUpDown className="size-3.5 text-muted-foreground" />
			</Link>

			<nav aria-label="Model" className="flex flex-col gap-4">
				<NavLink
					to={modelPaths.global(graph)}
					end
					className={({ isActive }) => cn(row, isActive && active)}
				>
					<Network className="size-3.5 text-muted-foreground" />
					Global model
				</NavLink>
				<NavLink
					to={modelPaths.stitches(graph)}
					className={({ isActive }) => cn(row, isActive && active)}
				>
					<Cable className="size-3.5 text-muted-foreground" />
					Stitches
				</NavLink>
				<NavLink
					to={modelPaths.guardrails(graph)}
					className={({ isActive }) => cn(row, isActive && active)}
				>
					<ShieldCheck className="size-3.5 text-muted-foreground" />
					Guardrails
				</NavLink>
				<NavLink
					to={modelPaths.database(graph)}
					className={({ isActive }) => cn(row, isActive && active)}
				>
					<Database className="size-3.5 text-muted-foreground" />
					<span className="flex-1">Database</span>
					{drift ? (
						<Badge tone="warning" aria-label={`${drift} drift findings`}>
							{drift}
						</Badge>
					) : null}
				</NavLink>

				<div className="flex flex-col gap-0.5">
					<div className="flex items-center px-2 pb-1">
						<Eyebrow className="flex-1">Models</Eyebrow>
						{canModel && (
							<Button
								variant="ghost"
								size="icon-xs"
								aria-label="New model"
								onClick={() => setAdding(true)}
							>
								<Plus />
							</Button>
						)}
					</div>
					{models.isPending && <Spinner className="m-2" />}
					{models.data?.map((m) => {
						const state = versionState(m);
						return (
							<NavLink
								key={m.id}
								to={modelPaths.model(graph, m.name)}
								className={({ isActive }) => cn(row, isActive && active)}
							>
								<span
									aria-hidden
									className="size-2 rounded-full"
									style={{ background: `var(--color-data-${hueOf(m.name)})` }}
								/>
								<span className="flex-1 truncate">{m.name}</span>
								{m.drift ? (
									<Badge
										tone="warning"
										aria-label={`${m.drift} drift findings`}
									>
										{m.drift}
									</Badge>
								) : null}
								<span className={cn("text-sm", state.tone)}>{state.text}</span>
							</NavLink>
						);
					})}
					{models.data?.length === 0 && (
						<p className="px-2 text-muted-foreground text-sm">No models yet.</p>
					)}
				</div>

				<div className="flex flex-col gap-0.5">
					<div className="flex items-center px-2 pb-1">
						<Eyebrow className="flex-1">Worlds</Eyebrow>
						{isAdmin && (
							<Button
								variant="ghost"
								size="icon-xs"
								aria-label="New World"
								onClick={() => setAddingWorld(true)}
							>
								<Plus />
							</Button>
						)}
					</div>
					{worlds.data?.map((w) => (
						<NavLink
							key={w.id}
							to={modelPaths.world(graph, w.name)}
							className={({ isActive }) => cn(row, isActive && active)}
						>
							<Globe className="size-3.5 text-muted-foreground" />
							<span className="flex-1 truncate">{w.name}</span>
							<span className="text-muted-foreground text-sm">
								{w.models.length} models
							</span>
						</NavLink>
					))}
					{worlds.data?.length === 0 && (
						<p className="px-2 text-muted-foreground text-sm">
							Every query sees every model.
						</p>
					)}
				</div>
			</nav>
			<NewModelDialog graph={graph} open={adding} onOpenChange={setAdding} />
			{addingWorld && (
				<WorldDialog
					graph={graph}
					open={addingWorld}
					onOpenChange={setAddingWorld}
				/>
			)}
		</div>
	);
}
