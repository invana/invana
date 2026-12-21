/**
 * The global model: every model in the Graph on one `<ModellerApp>`, each a
 * frame of its node types, drawn at the Detail the header picks (circles,
 * cards, schema cards). A model with an open draft is drawn as its draft, the
 * types it adds or changes marked (`data.change` from its staged changes). A
 * selected type, edge type or stitch opens the board's card (`?stitch=` opens one from a
 * link); a model with a draft shows a bar to review it.
 *
 * Connect: drag a type onto a type and the board's card holds
 * the form, an edge type inside one model, a stitch across two. While
 * dragging, a tooltip says what releasing does; while the form is open the
 * line stays, its pill the form's join (`≡ tag = code`). A pair
 * already stitched is refused and its stitch opened; a type onto itself is
 * refused while self-loops are an open canvas decision.
 *
 * Node type: a click with the node tool inside a model's frame places a
 * pending card there and the board asks for its name; Enter stages the type
 * in that model's draft and opens its card, Esc takes the card away.
 *
 * No models yet: the board keeps its chrome and its `empty` card offers the
 * four ways in and Bring in what you have (`Main.empty`).
 */
import { ModellerApp, type ModellerSelection } from "@invana/canvas-ui";
import type { GraphCanvas } from "@invana/graph";
import {
	Button,
	Card,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
	EmptyState,
	StatusDot,
} from "@invana/ui";
import { ChevronDown } from "lucide-react";
import { type ReactNode, useCallback, useMemo, useState } from "react";
import { useParams, useSearchParams } from "react-router";
import { count } from "@/app/PageTitle";
import { ProblemAlert } from "@/app/ProblemAlert";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { globalBoard, typeId } from "./board";
import { ChangesPanel } from "./ChangesPanel";
import { type End, useConnectCard } from "./ConnectPanel";
import { useEdgeTypeCard } from "./EdgeTypeCard";
import { isNotFound } from "./isNotFound";
import { NewModelDialog } from "./NewModelDialog";
import { PublishDialog } from "./PublishDialog";
import { usePendingType, withPending } from "./pendingType";
import { useGlobalModel, useGraph, useStagedByModel } from "./queries";
import { useStitchCard } from "./StitchCard";
import { useTypeCard } from "./TypeCard";
import { newTypeIconPicker } from "./TypeIcon";
import { BringInDialog, MODEL_FILES } from "./WaysIn";

/** A board node id, `Model.type`, as its two names. */
function endOf(id: string): End {
	const dot = id.indexOf(".");
	return { model: id.slice(0, dot), type: id.slice(dot + 1) };
}

/** What the node and connect tools say on a board with no model to put a type in. */
const NO_MODEL_YET = "No model yet: start one from the card.";

/** A way in the empty board's card offers — `NewModelDialog`'s `start`. */
type Way = "data" | "starter" | "file" | "blank";

/**
 * The empty board's card (`Main.empty`): what a model is, the labels the
 * database holds that no model declares, the four ways in, the files Import
 * takes, and Bring in what you have.
 */
function BoardEmpty({
	graph,
	undeclared,
}: {
	graph: string;
	undeclared: number;
}) {
	const [start, setStart] = useState<Way | null>(null);
	const [bringing, setBringing] = useState(false);
	return (
		<>
			<EmptyState
				aria-label={`No models in ${graph} yet`}
				className="w-[520px] max-w-full items-start gap-3 rounded-md border bg-card p-6 text-left text-sm shadow-lg"
				title={
					<span className="font-semibold text-base">
						No models in {graph} yet
					</span>
				}
				description={
					<>
						A model names the node and edge types the data holds.
						{undeclared > 0
							? ` The database has ${count(undeclared, "label")} that no model declares yet.`
							: ""}
					</>
				}
				actions={
					<>
						<Button size="sm" onClick={() => setStart("data")}>
							Draft from the data
						</Button>
						<Button
							size="sm"
							variant="secondary"
							onClick={() => setStart("starter")}
						>
							From a starter
						</Button>
						<Button
							size="sm"
							variant="secondary"
							onClick={() => setStart("file")}
						>
							Import a file
						</Button>
						<Button size="sm" variant="ghost" onClick={() => setStart("blank")}>
							Blank model
						</Button>
					</>
				}
				locks={
					<div className="flex flex-col items-start gap-2">
						<p className="text-muted-foreground text-xs">
							Import a file takes {MODEL_FILES}; the format comes from the
							extension.
						</p>
						<Button
							variant="link"
							size="sm"
							className="h-auto p-0"
							onClick={() => setBringing(true)}
						>
							Bring in what you have: models and data, and the order
						</Button>
					</div>
				}
			/>
			{start && (
				<NewModelDialog
					key={start}
					graph={graph}
					start={start}
					open
					onOpenChange={(next) => !next && setStart(null)}
				/>
			)}
			<BringInDialog graph={graph} open={bringing} onOpenChange={setBringing} />
		</>
	);
}

/** In a dev build, the board's canvas for the end-to-end specs, which drag on it. */
function exposeForSpecs(canvas: GraphCanvas | null) {
	if (import.meta.env.DEV)
		(
			window as { __invanaModellerApp?: GraphCanvas | null }
		).__invanaModellerApp = canvas;
}

export function GlobalModelPage() {
	const { graph = "" } = useParams();
	const board = useGlobalModel(graph);
	const info = useGraph(graph).data;
	// The engine's counts, as the status bar says them; no compare command exists in Studio yet, so none is passed.
	const facts = info
		? [
				count(info.models, "model"),
				`${info.node_types.toLocaleString()} node`,
				count(info.edge_types, "edge type"),
				count(info.stitches, "stitch", "stitches"),
			].join(" · ")
		: undefined;
	const [params, setParams] = useSearchParams();
	const linked = params.get("stitch");
	const [picked, setPicked] = useState<ModellerSelection>(null);
	const selected: ModellerSelection = linked
		? { kind: "edge", id: `stitch:${linked}` }
		: picked;
	const select = (next: ModellerSelection) => {
		if (linked) setParams({}, { replace: true });
		setPicked(next);
	};
	const [adding, setAdding] = useState(false);
	// The model whose publish dialog is open, from the draft bar.
	const [publishing, setPublishing] = useState<string | null>(null);
	const [linking, setLinking] = useState<{ from: End; to: End } | null>(null);
	const models = board.data?.models ?? [];
	const stitches = board.data?.stitches ?? [];
	// The node tool's type, placed and being named; once staged its card opens.
	const types = usePendingType(
		graph,
		models,
		useCallback(
			(model: string, type: string) =>
				setPicked({ kind: "node", id: typeId(model, type) }),
			[],
		),
	);
	// Each draft's staged changes: the board marks the types a draft adds or changes.
	const staged = useStagedByModel(graph, models);
	const stagedKey = JSON.stringify([...staged]);
	// biome-ignore lint/correctness/useExhaustiveDependencies: `staged` is new each render; its content is the key
	const data = useMemo(
		() =>
			withPending(
				globalBoard(models, stitches, staged),
				types.pending,
				models,
				true,
			),
		[models, stitches, types.pending, stagedKey],
	);

	// The board's one card: a pending connection's form, else the selection's card.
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
	const edgeModel = edge
		? models.find((m) => m.name === edge.model)
		: undefined;
	const deselect = () => select(null);
	// The open form's join or relationship, as the pill on the line the board keeps while it is open.
	const [linkLabel, setLinkLabel] = useState<string | null>(null);
	const connectCard = useConnectCard({
		graph,
		models,
		linking,
		onDone: () => setLinking(null),
		onLabel: setLinkLabel,
	});
	const edgeCard = useEdgeTypeCard({
		graph,
		model: edgeModel,
		edge: edge?.type ?? null,
		onClose: deselect,
	});
	const stitchCard = useStitchCard({ graph, stitch, onClose: deselect });
	const typeCard = useTypeCard({
		graph,
		model,
		type: selectedType ?? null,
		onClose: deselect,
	});
	const card = connectCard ?? typeCard ?? edgeCard ?? stitchCard;

	// A canvas page: the header and the status bar name and count it, so its title is for screen readers.
	const frame = (body: ReactNode) => (
		<div className="flex h-full flex-col">
			<h1 className="sr-only">Global model</h1>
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
	// No models: the board keeps its chrome, its card the ways in.
	if (models.length === 0)
		return frame(
			<ModellerApp
				data={data}
				summary={{ title: "Global model", ...(facts ? { facts } : {}) }}
				theme="tokens"
				onReady={exposeForSpecs}
				// The pill keeps the node and connect tools as `Main.empty` draws them; with no model they say why.
				addType={{ label: "Node type (N)", onPlace: () => NO_MODEL_YET }}
				connect={{ label: "Connect two types", onConnect: () => NO_MODEL_YET }}
				empty={
					<BoardEmpty
						graph={graph}
						undeclared={board.data?.undeclared?.length ?? 0}
					/>
				}
			/>,
		);

	/** The active stitch already joining the two ends, either way round. */
	const stitchBetween = (from: End, to: End) =>
		stitches.find(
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

	const onConnect = (source: string, target: string): string | null => {
		if (source === target) return "A type cannot be connected to itself.";
		const from = endOf(source);
		const to = endOf(target);
		if (from.model !== to.model) {
			const linkedAlready = stitchBetween(from, to);
			if (linkedAlready) {
				select({ kind: "edge", id: `stitch:${linkedAlready.id}` });
				return `${from.type} and ${to.type} are already stitched: the stitch is open.`;
			}
		}
		setLinking({ from, to });
		return null;
	};

	// The node tool: a click inside a model's frame (`model:<name>`) places a type in that model, to be named on the board.
	const onPlace = (at: { x: number; y: number }, frameId: string | null) => {
		const target = frameId?.startsWith("model:")
			? frameId.slice("model:".length)
			: null;
		if (!target || !models.some((m) => m.name === target))
			return "Pick a model's frame first.";
		return types.place(target, at);
	};

	// What releasing does, by the cursor: the type under it, and the stitch or edge type the drop starts.
	const describe = (source: string, target: string) => {
		if (source === target) return null;
		const from = endOf(source);
		const to = endOf(target);
		if (from.model === to.model)
			return {
				title: `${to.type} · ${to.model}`,
				text: `Release to add an edge type from ${from.type} to ${to.type} in ${to.model}.`,
			};
		const linked = stitchBetween(from, to);
		if (linked)
			return {
				title: "Already linked",
				text: linked.name
					? `${from.type} and ${to.type} are joined by the stitch ${linked.name}. A pair is linked once.`
					: `${from.type} and ${to.type} are already stitched. A pair is linked once.`,
			};
		return {
			title: `${to.type} · ${to.model}`,
			text: `Release to stitch ${from.type} (${from.model}) to ${to.type} (${to.model}).`,
		};
	};

	const drafts = models.filter((m) => m.draft !== null);

	return frame(
		<>
			<ModellerApp
				data={data}
				summary={{ title: "Global model", ...(facts ? { facts } : {}) }}
				selected={selected}
				onSelect={select}
				theme="tokens"
				onReady={exposeForSpecs}
				connect={{
					label: "Connect two types",
					hint: "Drag a type onto a type: inside a model an edge type, across models a stitch",
					onConnect,
					describe,
					// While the form is open the drop's line stays, its pill the form's join.
					pending: linking
						? {
								sourceId: typeId(linking.from.model, linking.from.type),
								targetId: typeId(linking.to.model, linking.to.type),
								label: linkLabel,
							}
						: null,
				}}
				addType={{
					label: "Node type (N)",
					onPlace,
					onName: types.name,
					onDrop: types.drop,
					iconPicker: newTypeIconPicker,
					onIcon: types.icon,
				}}
				changes={{ component: ChangesPanel, staged: info?.staged ?? 0 }}
				card={card}
			/>
			{types.iconError ? (
				<div className="-translate-x-1/2 absolute bottom-24 left-1/2 z-10">
					<ProblemAlert error={types.iconError} />
				</div>
			) : null}
			{drafts.length > 0 && (
				<Card className="-translate-x-1/2 absolute bottom-12 left-1/2 z-10 flex items-center gap-3 px-3 py-1.5 shadow-md">
					<StatusDot tone="warning" />
					<span className="text-sm">
						{drafts.length === 1
							? `${drafts[0].name} v${drafts[0].draft} draft · ${drafts[0].staged} staged`
							: `${drafts.length} drafts open · ${info?.staged ?? 0} staged`}
					</span>
					{drafts.length === 1 ? (
						<Button size="xs" onClick={() => setPublishing(drafts[0].name)}>
							Review and publish
						</Button>
					) : (
						<DropdownMenu>
							<DropdownMenuTrigger asChild>
								<Button size="xs">
									Review and publish <ChevronDown />
								</Button>
							</DropdownMenuTrigger>
							<DropdownMenuContent align="end">
								{drafts.map((m) => (
									<DropdownMenuItem
										key={m.name}
										onSelect={() => setPublishing(m.name)}
									>
										{m.name} v{m.draft} draft · {m.staged} staged
									</DropdownMenuItem>
								))}
							</DropdownMenuContent>
						</DropdownMenu>
					)}
				</Card>
			)}
			{drafts.map((m) => (
				<PublishDialog
					key={m.name}
					graph={graph}
					model={m}
					open={publishing === m.name}
					onOpenChange={(o) => !o && setPublishing(null)}
				/>
			))}
		</>,
	);
}
