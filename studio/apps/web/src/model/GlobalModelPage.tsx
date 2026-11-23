/**
 * The global model: every model in the Graph on one `<SchemaBoard>`, each a
 * frame of its node types, drawn at the Detail the header picks (circles,
 * cards, schema cards). A model with an open draft is drawn as its draft. A
 * selected type opens a floating card; a model with a draft shows a bar to
 * review it.
 */
import { SchemaBoard, type SchemaBoardSelection } from "@invana/canvas-ui";
import { Button, Card, EmptyState, Spinner, StatusDot } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useAuth } from "@invana-studio/auth";
import { useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import { globalBoard } from "./board";
import { NewModelDialog } from "./NewModelDialog";
import { modelPaths } from "./paths";
import { useGlobalModel } from "./queries";
import { TypeCard } from "./TypeCard";

export function GlobalModelPage() {
	const { graph = "" } = useParams();
	const { user } = useAuth();
	const board = useGlobalModel(graph);
	const [selected, setSelected] = useState<SchemaBoardSelection>(null);
	const [adding, setAdding] = useState(false);
	const models = board.data?.models ?? [];
	const stitches = board.data?.stitches ?? [];
	const data = useMemo(() => globalBoard(models, stitches), [models, stitches]);

	if (board.isPending)
		return (
			<div className="flex h-full items-center justify-center">
				<Spinner />
			</div>
		);
	if (board.isError)
		return (
			<p role="alert" className="p-6 text-destructive">
				{problemMessage(board.error)}
			</p>
		);
	if (models.length === 0)
		return (
			<div className="flex h-full items-center justify-center p-6">
				<EmptyState
					title="No models yet"
					description="The global model draws every model in this Graph. Start one blank, from a starter, or from a LinkML file."
					actions={
						user?.role === "admin" && (
							<Button onClick={() => setAdding(true)}>New model</Button>
						)
					}
				/>
				<NewModelDialog graph={graph} open={adding} onOpenChange={setAdding} />
			</div>
		);

	const node = selected?.kind === "node" ? selected.id : null;
	const [selectedModel, selectedType] = node?.split(".") ?? [];
	const model = models.find((m) => m.name === selectedModel);
	const drafts = models.filter((m) => m.draft !== null);
	const nodeTypes = models.reduce((n, m) => n + m.node_types, 0);
	const edgeTypes = models.reduce((n, m) => n + m.edge_types, 0);

	return (
		<div className="relative h-full">
			<SchemaBoard
				data={data}
				title={`Global model · ${models.length} models · ${nodeTypes} node · ${edgeTypes} edge types`}
				selected={selected}
				onSelect={setSelected}
				theme="tokens"
			/>
			{model && selectedType && (
				<TypeCard
					graph={graph}
					model={model}
					type={selectedType}
					onClose={() => setSelected(null)}
				/>
			)}
			{drafts.length > 0 && (
				<Card className="-translate-x-1/2 absolute bottom-12 left-1/2 z-10 flex items-center gap-3 px-3 py-1.5 shadow-md">
					<StatusDot tone="warning" />
					<span className="text-sm">
						{drafts
							.map((m) => `${m.name} v${m.draft} draft · ${m.staged} staged`)
							.join(" · ")}
					</span>
					<Button asChild size="xs">
						<Link to={modelPaths.model(graph, drafts[0].name)}>Review</Link>
					</Button>
				</Card>
			)}
		</div>
	);
}
