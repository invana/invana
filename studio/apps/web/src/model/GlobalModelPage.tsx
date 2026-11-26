/**
 * The global model: every model in the Graph on one `<SchemaBoard>`, each a
 * frame of its node types, drawn at the Detail the header picks (circles,
 * cards, schema cards). A model with an open draft is drawn as its draft. A
 * selected type, edge type or stitch opens a floating card (`?stitch=` opens one from a
 * link); a model with a draft shows a bar to review it.
 *
 * Connect (modellers and admins): drag a type onto a type and the dock opens
 * the form, an edge type inside one model, a stitch across two. A pair
 * already stitched is refused and its stitch opened; a type onto itself is
 * refused while self-loops are an open canvas decision.
 */
import { SchemaBoard, type SchemaBoardSelection } from "@invana/canvas-ui";
import type { GraphCanvas } from "@invana/graph";
import { Button, Card, EmptyState, StatusDot } from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import { type ReactNode, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { askA, ErrorAlert, Loading, NotFound } from "@/app/states";
import { globalBoard } from "./board";
import { ConnectPanel, type End } from "./ConnectPanel";
import { EdgeTypeCard } from "./EdgeTypeCard";
import { isNotFound } from "./isNotFound";
import { NewModelDialog } from "./NewModelDialog";
import { modelPaths } from "./paths";
import { useGlobalModel, useGraph } from "./queries";
import { StitchCard } from "./StitchCard";
import { TypeCard } from "./TypeCard";

/** A board node id, `Model.type`, as its two names. */
function endOf(id: string): End {
	const dot = id.indexOf(".");
	return { model: id.slice(0, dot), type: id.slice(dot + 1) };
}

/** In a dev build, the board's canvas for the end-to-end specs, which drag on it. */
function exposeForSpecs(canvas: GraphCanvas | null) {
	if (import.meta.env.DEV)
		(
			window as { __invanaSchemaBoard?: GraphCanvas | null }
		).__invanaSchemaBoard = canvas;
}

export function GlobalModelPage() {
	const { graph = "" } = useParams();
	const { canModel } = useRole();
	const board = useGlobalModel(graph);
	const info = useGraph(graph).data;
	const [params, setParams] = useSearchParams();
	const linked = params.get("stitch");
	const [picked, setPicked] = useState<SchemaBoardSelection>(null);
	const selected: SchemaBoardSelection = linked
		? { kind: "edge", id: `stitch:${linked}` }
		: picked;
	const select = (next: SchemaBoardSelection) => {
		if (linked) setParams({}, { replace: true });
		setPicked(next);
	};
	const [adding, setAdding] = useState(false);
	const [linking, setLinking] = useState<{ from: End; to: End } | null>(null);
	const models = board.data?.models ?? [];
	const stitches = board.data?.stitches ?? [];
	const data = useMemo(() => globalBoard(models, stitches), [models, stitches]);

	// The lead is the engine's own counts of the Graph, never summed here.
	const lead = info
		? [
				count(info.models, "model"),
				count(info.node_types, "node type"),
				count(info.edge_types, "edge type"),
				count(info.stitches, "stitch", "stitches"),
			].join(" · ")
		: undefined;
	const title = (
		<PageTitle
			title="Global model"
			lead={lead}
			actions={
				<Button
					size="sm"
					disabled={!canModel}
					title={
						canModel ? undefined : String(askA("modeller", "start a model"))
					}
					onClick={() => setAdding(true)}
				>
					New model
				</Button>
			}
		/>
	);
	const frame = (body: ReactNode) => (
		<div className="flex h-full flex-col">
			<div className="px-6 pt-5 pb-3">{title}</div>
			<div className="relative min-h-0 flex-1 [contain:inline-size]">
				{body}
			</div>
			<NewModelDialog graph={graph} open={adding} onOpenChange={setAdding} />
		</div>
	);

	if (board.isPending) return frame(<Loading />);
	if (board.isError)
		return frame(
			isNotFound(board.error) ? (
				<NotFound thing="Graph" backTo="/" backLabel="Home" />
			) : (
				<div className="p-6">
					<ErrorAlert
						error={board.error}
						onRetry={() => void board.refetch()}
					/>
				</div>
			),
		);
	if (models.length === 0)
		return frame(
			<div className="flex h-full items-center justify-center p-6">
				<EmptyState
					title="No models yet"
					description={`The global model draws every model in this Graph. ${
						canModel
							? "Start one blank, from a starter, from the data, or from a file: LinkML or an OWL ontology."
							: askA("modeller", "start one")
					}`}
					actions={
						canModel && (
							<Button onClick={() => setAdding(true)}>New model</Button>
						)
					}
				/>
			</div>,
		);

	const onConnect = (source: string, target: string): string | null => {
		if (source === target) return "A type cannot be connected to itself.";
		const from = endOf(source);
		const to = endOf(target);
		if (from.model !== to.model) {
			const linkedAlready = stitches.find(
				(s) =>
					s.state === "active" &&
					((s.from_model === from.model &&
						s.from_type === from.type &&
						s.to_model === to.model &&
						s.to_type === to.type) ||
						(s.from_model === to.model &&
							s.from_type === to.type &&
							s.to_model === from.model &&
							s.to_type === from.type)),
			);
			if (linkedAlready) {
				select({ kind: "edge", id: `stitch:${linkedAlready.id}` });
				return `${from.type} and ${to.type} are already stitched: the stitch is open.`;
			}
		}
		setLinking({ from, to });
		return null;
	};

	const node = selected?.kind === "node" ? selected.id : null;
	const stitch =
		selected?.kind === "edge" && selected.id.startsWith("stitch:")
			? stitches.find((s) => `stitch:${s.id}` === selected.id)
			: undefined;
	const edge =
		selected?.kind === "edge" && !selected.id.startsWith("stitch:")
			? endOf(selected.id)
			: null;
	const [selectedModel, selectedType] = node?.split(".") ?? [];
	const model = models.find((m) => m.name === selectedModel);
	const edgeModel = edge && models.find((m) => m.name === edge.model);
	const drafts = models.filter((m) => m.draft !== null);

	return frame(
		<>
			<SchemaBoard
				data={data}
				selected={selected}
				onSelect={select}
				theme="tokens"
				onReady={exposeForSpecs}
				connect={
					canModel
						? {
								label: "Connect two types",
								onConnect,
								panel: linking && (
									<ConnectPanel
										graph={graph}
										models={models}
										from={linking.from}
										to={linking.to}
										onDone={() => setLinking(null)}
									/>
								),
								panelLabel: "Connect",
								onClosePanel: () => setLinking(null),
							}
						: undefined
				}
			/>
			{model && selectedType && (
				<TypeCard
					graph={graph}
					model={model}
					type={selectedType}
					onClose={() => select(null)}
				/>
			)}
			{edge && edgeModel && (
				<EdgeTypeCard
					key={`${edge.model}.${edge.type}`}
					graph={graph}
					model={edgeModel}
					edge={edge.type}
					canModel={canModel}
					onClose={() => select(null)}
				/>
			)}
			{stitch && (
				<StitchCard
					graph={graph}
					stitch={stitch}
					onClose={() => select(null)}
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
		</>,
	);
}
