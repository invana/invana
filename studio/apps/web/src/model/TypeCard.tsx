/**
 * The floating card a selected node type opens on a board: what it maps to,
 * its key, the edge types that touch it, and the way into it. It floats over
 * the board, so the right region stays the assistant's.
 */
import { dataVar } from "@invana/styling/color";
import { Badge, Button, Card } from "@invana/ui";
import { X } from "lucide-react";
import { Link } from "react-router";
import { AddToAssistant } from "@/assistant/AddToAssistant";
import { drawnVersion, hueOf } from "./board";
import { modelPaths } from "./paths";
import type { ModelInfo } from "./queries";

export function TypeCard({
	graph,
	model,
	type,
	onClose,
}: {
	graph: string;
	model: ModelInfo;
	type: string;
	onClose: () => void;
}) {
	const version = drawnVersion(model);
	const node = version?.node_types.find((t) => t.name === type);
	if (!version || !node) return null;
	const key = node.properties.find((p) => p.key);
	const edges = version.edge_types.filter(
		(e) => e.source === node.name || e.target === node.name,
	);
	return (
		<Card
			role="region"
			aria-label={`${node.name}, selected`}
			className="absolute top-3 right-3 z-10 w-80 gap-0 p-0 shadow-lg"
		>
			<div className="flex h-control-lg items-center gap-2 border-b px-3">
				<span
					aria-hidden
					className="size-2.5 rounded-full"
					style={{ background: dataVar(hueOf(model.name)) }}
				/>
				<span className="font-semibold">{node.name}</span>
				<span className="flex-1 truncate text-muted-foreground text-sm">
					{model.name} · node type
				</span>
				<AddToAssistant
					icon
					chip={{
						kind: "type",
						ref: `${model.name}/${node.key}`,
						label: `${model.name}.${node.name}`,
					}}
				/>
				<Button
					variant="ghost"
					size="icon-xs"
					aria-label="Close"
					onClick={onClose}
				>
					<X />
				</Button>
			</div>
			<div className="flex flex-col gap-3 p-3 text-sm">
				<dl className="grid grid-cols-[96px_1fr] gap-y-1.5">
					<dt className="text-muted-foreground">Label in DB</dt>
					<dd className="font-mono">{node.label}</dd>
					<dt className="text-muted-foreground">Key</dt>
					<dd>{key?.name ?? "none"}</dd>
					<dt className="text-muted-foreground">Properties</dt>
					<dd>{node.properties.length}</dd>
					<dt className="text-muted-foreground">Version</dt>
					<dd className="flex gap-1.5">
						{model.active && (
							<Badge tone="success">v{model.active} active</Badge>
						)}
						{model.draft && <Badge tone="warning">v{model.draft} draft</Badge>}
					</dd>
				</dl>
				{edges.length > 0 && (
					<ul className="flex flex-col gap-1">
						{edges.map((e) => (
							<li key={e.key}>
								{e.name} · {e.source} → {e.target}
							</li>
						))}
					</ul>
				)}
				<div className="flex gap-2">
					<Button asChild variant="outline" size="sm">
						<Link to={modelPaths.type(graph, model.name, node.key)}>
							Open type
						</Link>
					</Button>
					<Button asChild variant="ghost" size="sm">
						<Link to={modelPaths.model(graph, model.name)}>
							Open {model.name}
						</Link>
					</Button>
				</div>
			</div>
		</Card>
	);
}
