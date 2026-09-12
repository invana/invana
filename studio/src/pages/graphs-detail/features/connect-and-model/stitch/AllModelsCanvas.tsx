/**
 * All models — every published model on one canvas (stitch-models.md ST14).
 *
 * A model is a group frame, its node types are the members, and a **stitch is
 * the only edge allowed to cross a frame**. None of that is drawn by hand: the
 * frame is `@invana/graph`'s group (`style.group` + `parentId`), ELK packs the
 * members inside it (ST20), and a crossing is a crossing because its endpoints
 * sit in two different groups.
 *
 * **Altitude is collapse** (ST15). Below the zoom threshold every frame carries
 * the `collapsed` state: a `tabbed-rect` closes to its own tab, so each model
 * reads as one named folder and the layer re-routes every stitch onto it. Above
 * the threshold the frames open and the same edges land back on the types they
 * always named. One canvas, one data build, nothing hidden from the reader.
 *
 * It does not write. Authoring a model is the model canvas, on a draft (ME1);
 * this draws published versions and declares stitches between them.
 */

import {
	useCommitStitchesMutation,
	useDiscardStitchesMutation,
} from "@/hooks/queries/useModels";
import {
	FRAME_TYPE,
	type FrameEdgeData,
	type FrameNodeData,
	type ModelFrame,
	STITCH_ANCHOR,
	buildAllModelsData,
	frameIdOf,
	hueTokenForIndex,
	parseMemberId,
} from "@/pages/graphs-detail/features/connect-and-model/stitch/allModels";
import { DeclareStitchDialog } from "@/pages/graphs-detail/features/connect-and-model/stitch/components/DeclareStitchDialog";
import { useAllModels } from "@/pages/graphs-detail/features/connect-and-model/stitch/useAllModels";
import { readCanvasThemeConfig } from "@/pages/graphs-detail/features/explorer";
import type { LinkKind } from "@/types/models";
import {
	BackgroundLayer,
	ClickSelectBehaviour,
	CollapseExpandBehaviour,
	DragNodeBehaviour,
	DragPanBehaviour,
	DrawEdgeBehaviour,
	ElkLayout,
	GraphCanvas,
	GraphLayer,
	PinchZoomBehaviour,
	WheelZoomBehaviour,
	useFitContent,
	useGraphCanvas,
	useGraphCanvasUpdate,
	useZoom,
} from "@invana/canvas-react";
import { ToolbarItems } from "@invana/canvas-ui";
import type { ToolbarItem } from "@invana/canvas-ui";
import { Slider } from "@invana/forms";
import { COLLAPSED_STATE } from "@invana/graph";
import type {
	EdgeStyle,
	GraphEdge,
	GraphLayer as GraphLayerEngine,
	GraphNode,
	NodeStyle,
	ResolvableEdgeStyle,
	ResolvableNodeStyle,
} from "@invana/graph";
import { useTheme } from "@invana/themes";
import {
	Badge,
	Button,
	EmptyState,
	Legend,
	LegendItem,
	Spinner,
} from "@invana/ui";
import ElkWorker from "elkjs/lib/elk-worker.min.js?worker";
import {
	AlertTriangle,
	Boxes,
	Check,
	Link2,
	Maximize2,
	MousePointer2,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

const LAYER_ID = "graph";
const LAYOUT_ID = "elk-all-models";

/**
 * Below this zoom every frame is closed and the canvas reads as the
 * constellation; above it they open. One number, because two (a separate
 * open-at and close-at) is a hysteresis nobody asked for and a reader cannot
 * predict.
 */
const ALTITUDE_THRESHOLD = 0.62;

/** The ends of the altitude track. Below the threshold is the constellation. */
const MIN_ZOOM = 0.2;
const MAX_ZOOM = 4;
/** Where "Types" lands — comfortably past the threshold, not at the far end. */
const TYPES_ZOOM = 1;

const frameStyleFor = (n: GraphNode): NodeStyle => {
	const d = (n.data ?? {}) as FrameNodeData;
	return {
		shape: {
			kind: "tabbed-rect",
			width: 220,
			height: 140,
			tabWidth: 190,
			tabHeight: 26,
			cornerRadius: 6,
			tabAlign: "left",
			tabSkew: 10,
		},
		// The presence of this field is what makes the node a group; everything
		// else here is how the frame looks.
		group: {
			autoFit: true,
			padding: 26,
			// The tab auto-sizes to the measured title — leaving `tabWidth` unset is
			// what keeps a row of frames with differently-sized names consistent.
			headerHeight: 26,
			behindChildren: true,
			tabAlign: "left",
			tabSkew: 10,
			togglePlacement: "top-right",
			width: 220,
			height: 140,
		},
		bgFill: d.hue,
		bgAlpha: 0.07,
		bgStrokeColor: d.hue,
		bgStrokeAlpha: 0.5,
		bgStrokeWidth: 1.5,
		// Two lines in the tab, because the tab auto-sizes to what it is given:
		// the model, and the version of it this canvas is drawing.
		labelText: `${d.modelName}\n${d.caption ?? ""}`.trim(),
		// A `tabbed-rect` routes every `inside-*` placement into its **tab**, so
		// the model's name sits on the boundary rather than over the types inside
		// it — and it takes no offsets and no background pill, because the tab is
		// real geometry rather than a floated chip.
		labelPlacement: "inside-center",
		labelColor: d.hue,
		// The frame body is a 7%% wash; without this the title inherits that and
		// a named boundary reads as an unnamed one.
		labelAlpha: 1,
		labelFontSize: 13,
		labelFontWeight: 700,
	};
};

// Members keep the layer template — a per-node style would REPLACE it and leave
// a floating label with no circle (the model canvas learned this the hard way).
// The only per-model thing a member needs is its hue, which rides on `data`.
const MEMBER_STYLE: ResolvableNodeStyle<GraphNode> = {
	shape: { kind: "circle", radius: 15 },
	bgFill: (n) => (n.data as FrameNodeData | undefined)?.hue ?? 0x9199a1,
	bgStrokeWidth: 2,
	bgStrokeColor: 0x181a1b,
	labelText: (n) => {
		const d = n.data as FrameNodeData | undefined;
		const name = d?.typeName ?? String(n.id);
		return d?.props ? `${name}\n${d.props} props` : name;
	},
	labelColor: 0x9199a1,
	labelFontSize: 12,
	labelPlacement: "bottom",
	labelOffsetY: 4,
};

// A stitch wears the edge token, never a model's hue — it belongs to neither of
// the two models it joins (ST17).
const EDGE_STYLE: ResolvableEdgeStyle<GraphEdge> = {
	strokeColor: 0x646b73,
	strokeWidth: 1.5,
	labelText: (e) => (e.data as FrameEdgeData | undefined)?.label ?? "",
	labelColor: 0x9199a1,
	labelFontSize: 10,
};

/**
 * An anchor is dashed: it states that two types are one entity, which is not a
 * traversal and should not be drawn as one. It is a per-edge style rather than a
 * resolver because a resolver has to return *some* dash for every edge, and
 * "no dash" is not a value it can return.
 */
const STAGED_STYLE: EdgeStyle = {
	strokeColor: 0x2bab5a,
	strokeWidth: 2,
	strokeDashArray: [6, 4],
	labelColor: 0x2bab5a,
	labelFontSize: 10,
};

const ANCHOR_STYLE: EdgeStyle = {
	strokeColor: 0x646b73,
	strokeWidth: 1.5,
	strokeDashArray: [6, 4],
	labelColor: 0x9199a1,
	labelFontSize: 10,
};

function ThemeBridge() {
	const { variantId, isDark } = useTheme();
	const update = useGraphCanvasUpdate();
	// biome-ignore lint/correctness/useExhaustiveDependencies: variantId/isDark are trigger-only — the effect re-reads the live DOM tokens
	useEffect(() => {
		const id = requestAnimationFrame(() => update(readCanvasThemeConfig()));
		return () => cancelAnimationFrame(id);
	}, [variantId, isDark, update]);
	return null;
}

/**
 * Zoom drives altitude (ST15). Crossing the threshold collapses or expands every
 * frame; a person who then opens one frame by hand keeps it open until the next
 * crossing, because a canvas that undoes a deliberate click on the next wheel
 * tick is a canvas nobody trusts.
 */
function AltitudeBridge({
	frameIds,
	onAltitude,
}: {
	frameIds: readonly string[];
	onAltitude: (closed: boolean) => void;
}) {
	const canvas = useGraphCanvas();
	const { zoom } = useZoom();
	const closed = zoom < ALTITUDE_THRESHOLD;
	const lastRef = useRef<boolean | null>(null);

	useEffect(() => {
		if (lastRef.current === closed) return;
		lastRef.current = closed;
		const layer = canvas.layers.get<GraphLayerEngine>(LAYER_ID);
		if (!layer) return;
		for (const id of frameIds) {
			layer.store.setNodeState(id, COLLAPSED_STATE, closed);
		}
		onAltitude(closed);
	}, [closed, frameIds, canvas, onAltitude]);

	return null;
}

/**
 * Runs the registered ELK layout — on new data, and again whenever the altitude
 * flips. Collapsing is a *state* change, not a topology one, so nothing re-runs
 * the solve on its own: without this the frames would close but keep the spacing
 * they were given while open, and a constellation with model-sized gaps between
 * five tabs reads as a bug. `end → fitContent` is wired by `<ElkLayout>` itself.
 */
function AllModelsLayout({
	signature,
	closed,
}: {
	signature: string;
	closed: boolean;
}) {
	const canvas = useGraphCanvas();
	// biome-ignore lint/correctness/useExhaustiveDependencies: signature/closed are the triggers; the layout reads the live layer
	useEffect(() => {
		if (!canvas) return;
		void canvas.runLayout(LAYOUT_ID);
	}, [canvas, signature, closed]);
	return null;
}

/**
 * Altitude, as a control rather than a readout (ST23).
 *
 * It reports where the camera is and takes it there — dragging the track sets
 * the zoom, which is what flips every frame through `AltitudeBridge`. Zoom stays
 * the natural gesture; this is the one that does not require knowing that.
 *
 * The track is linear in log-zoom because zoom is multiplicative: half the
 * travel between 0.25× and 4× has to be 1×, not 2.1×.
 */
/** Hands `fitContent` out of the canvas context so the palette can call it. */
function FitBridge({
	handoff,
}: {
	handoff: { current: ((padding?: number) => void) | null };
}) {
	const { fitContent } = useFitContent(LAYER_ID);
	useEffect(() => {
		handoff.current = (p?: number) => fitContent(p ?? 60);
		return () => {
			handoff.current = null;
		};
	}, [fitContent, handoff]);
	return null;
}

function AltitudeControl() {
	const { zoom, setZoom } = useZoom();
	const closed = zoom < ALTITUDE_THRESHOLD;
	const toSlider = (z: number) =>
		Math.round(
			((Math.log(Math.min(Math.max(z, MIN_ZOOM), MAX_ZOOM)) -
				Math.log(MIN_ZOOM)) /
				(Math.log(MAX_ZOOM) - Math.log(MIN_ZOOM))) *
				100,
		);
	const fromSlider = (v: number) =>
		Math.exp(
			Math.log(MIN_ZOOM) +
				(v / 100) * (Math.log(MAX_ZOOM) - Math.log(MIN_ZOOM)),
		);

	return (
		<div className="absolute right-3 bottom-3 z-10 flex items-center gap-2.5 rounded-sm border bg-card px-3 py-1.5 text-meta shadow-sm">
			<span className="font-medium text-foreground">Altitude</span>
			<button
				type="button"
				className={
					closed ? "font-medium text-foreground" : "text-muted-foreground"
				}
				onClick={() => setZoom(MIN_ZOOM)}
			>
				Models
			</button>
			<Slider
				className="w-28"
				min={0}
				max={100}
				step={1}
				value={[toSlider(zoom)]}
				onValueChange={(next: number[]) => setZoom(fromSlider(next[0] ?? 0))}
				aria-label="Altitude — models to types"
			/>
			<button
				type="button"
				className={
					closed ? "text-muted-foreground" : "font-medium text-foreground"
				}
				onClick={() => setZoom(TYPES_ZOOM)}
			>
				Types
			</button>
		</div>
	);
}

interface Props {
	username: string;
	graphSlug: string;
	/** Open one model's own canvas — the double-click way out of the constellation. */
	onOpenModel?: (modelId: string) => void;
}

export function AllModelsCanvas({ username, graphSlug, onOpenModel }: Props) {
	const { frames, links, unpublished, isLoading, isError, error } =
		useAllModels(username, graphSlug);
	const commit = useCommitStitchesMutation(username, graphSlug);
	const discard = useDiscardStitchesMutation(username, graphSlug);

	const build = useMemo(
		() => buildAllModelsData(frames, links),
		[frames, links],
	);

	const frameIds = useMemo(
		() => frames.map((t) => frameIdOf(t.modelId)),
		[frames],
	);

	const [closed, setClosed] = useState(true);
	const onAltitude = useCallback((v: boolean) => setClosed(v), []);

	// `select` drags a frame; `stitch` drags a crossing. They cannot both be on —
	// both behaviours start on node pointer-down.
	const [tool, setTool] = useState<"select" | "stitch">("select");
	const [declaring, setDeclaring] = useState<{
		kind: LinkKind;
		sourceKey: string;
		targetKey: string;
	} | null>(null);
	const [refusal, setRefusal] = useState<string | null>(null);
	const fitRef = useRef<((padding?: number) => void) | null>(null);

	const versionOf = useMemo(() => {
		const out = new Map<string, string | null>();
		for (const f of frames) out.set(f.modelId, f.versionId);
		return out;
	}, [frames]);

	/**
	 * The drag names both ends (ST19). It always returns `null` — the store must
	 * not gain an edge here, because a stitch is a declared row, not a drawing.
	 * The dialog is the same one the Stitches drawer opens (ST11).
	 */
	const createEdge = useCallback(
		(source: string, target: string) => {
			const from = parseMemberId(source);
			const to = parseMemberId(target);
			if (!from || !to) return null;
			if (from.modelId === to.modelId) {
				// Inside one frame this would be an edge type, and this canvas draws
				// published versions — authoring belongs to the model canvas (ME1).
				setRefusal(
					"Both types are in the same model. A stitch crosses a boundary — an edge inside one is that model's own edge type, authored on its draft.",
				);
				return null;
			}
			const sourceVersion = versionOf.get(from.modelId);
			const targetVersion = versionOf.get(to.modelId);
			if (!sourceVersion || !targetVersion) {
				// ST8 — a draft has nothing immutable to bind.
				setRefusal(
					"A stitch binds published versions. One of these models has nothing published yet.",
				);
				return null;
			}
			setRefusal(null);
			setDeclaring({
				kind: "anchor",
				sourceKey: `${sourceVersion}::${from.typeName}`,
				targetKey: `${targetVersion}::${to.typeName}`,
			});
			return null;
		},
		[versionOf],
	);

	const tools: ToolbarItem[] = [
		{
			key: "select",
			type: "toggle",
			icon: MousePointer2,
			label: "Select — drag a frame to move it",
			active: tool === "select",
			onToggle: () => setTool("select"),
		},
		{
			key: "stitch",
			type: "toggle",
			icon: Link2,
			label: "Declare a stitch — drag a type onto a type in another model",
			active: tool === "stitch",
			onToggle: () => setTool("stitch"),
		},
		{ key: "sep", type: "divider" },
		{
			key: "fit",
			type: "button",
			icon: Maximize2,
			label: "Fit every model in view",
			onClick: () => fitRef.current?.(),
		},
	];

	// Every node carries the template except the frames, whose own style is what
	// makes them groups. Built here rather than in the data builder so style stays
	// out of the payload and the builder stays pure.
	const data = useMemo(() => {
		const nodes = build.data.nodes.map((n) =>
			n.type === FRAME_TYPE ? { ...n, style: frameStyleFor(n) } : n,
		);
		const edges = build.data.edges.map((e) => {
			const d = e.data as FrameEdgeData | undefined;
			// Staged reads differently from committed, on the canvas as in the
			// list (ME5): what is about to land, before what already has.
			if (d?.staged) {
				return {
					...e,
					style: { ...STAGED_STYLE, labelText: `${d.label} · staged` },
				};
			}
			if (e.type === STITCH_ANCHOR) {
				return {
					...e,
					style: { ...ANCHOR_STYLE, labelText: d?.label ?? "" },
				};
			}
			return e;
		});
		return { nodes, edges };
	}, [build]);

	const hasCrossings = build.stitchCount > 0;

	const signature = useMemo(
		() => `${data.nodes.length}:${data.edges.length}`,
		[data],
	);

	if (isError) {
		return (
			<div className="flex h-full w-full items-center justify-center p-6">
				<EmptyState
					icon={<AlertTriangle />}
					title="The models could not be read"
					description={
						error instanceof Error
							? error.message
							: "The engine did not answer for this graph."
					}
				/>
			</div>
		);
	}

	if (isLoading) {
		return (
			<div className="flex h-full w-full items-center justify-center">
				<Spinner />
			</div>
		);
	}

	if (frames.length === 0) {
		return (
			<div className="flex h-full w-full items-center justify-center p-6">
				<EmptyState
					icon={<Boxes />}
					title="No models yet"
					description="All models draws every model in this Graph. Author one, or import a starter, and it appears here as its own frame."
				/>
			</div>
		);
	}

	return (
		<div className="relative h-full w-full bg-background">
			<GraphCanvas
				autoResize
				config={{ activeLayout: LAYOUT_ID }}
				className="h-full w-full"
			>
				<BackgroundLayer
					id="background"
					type="pattern"
					patternType="dots"
					alpha={0.5}
					backgroundColor="#181a1b"
					color="#2b2e31"
				/>
				<GraphLayer
					id={LAYER_ID}
					data={data}
					node={{ style: MEMBER_STYLE }}
					edge={{ style: EDGE_STYLE }}
				/>
				<ThemeBridge />

				<DragPanBehaviour id="pan" enabled />
				<WheelZoomBehaviour id="wheel" enabled />
				<PinchZoomBehaviour id="pinch" enabled />
				<DragNodeBehaviour id="drag-node" enabled={tool === "select"} />
				<DrawEdgeBehaviour
					id="draw-edge"
					targetLayerId={LAYER_ID}
					enabled={tool === "stitch"}
					createEdge={createEdge}
				/>
				<ClickSelectBehaviour id="click-select" enabled />
				{/* The +/- on a frame's rim — the other way to change altitude, one
				    model at a time rather than all of them. */}
				<CollapseExpandBehaviour id="collapse-expand" enabled />

				<ElkLayout
					id={LAYOUT_ID}
					targetLayerId={LAYER_ID}
					options={{
						// `layered` earns its keep only when edges cross between
						// frames; with none, every frame lands in one layer and the
						// canvas reads as a column. `rectpacking` fills the viewport
						// instead, which is what a set of unrelated frames wants.
						algorithm: hasCrossings ? "layered" : "rectpacking",
						direction: "RIGHT",
						includeGroups: true,
						nodeSpacing: 48,
						layerSpacing: 96,
						workerFactory: () => new ElkWorker(),
					}}
				/>

				<AltitudeBridge frameIds={frameIds} onAltitude={onAltitude} />
				<AltitudeControl />
				<FitBridge handoff={fitRef} />
				<AllModelsLayout signature={signature} closed={closed} />
			</GraphCanvas>

			{build.stagedCount > 0 ? (
				<div className="-translate-x-1/2 absolute bottom-3 left-1/2 z-10 flex items-center gap-2.5 rounded-sm border bg-card py-1.5 pr-2 pl-3 shadow-sm">
					<span className="size-1.5 rounded-full bg-warning" />
					<span className="text-meta">
						{build.stagedCount}{" "}
						{build.stagedCount === 1 ? "stitch" : "stitches"} staged{" "}
						<span className="text-muted-foreground">
							— the union changes nothing until you commit
						</span>
					</span>
					<Button
						size="xs"
						onClick={() => commit.mutate(undefined as never)}
						disabled={commit.isPending}
					>
						<Check />
						Commit
					</Button>
					<Button
						size="xs"
						variant="ghost"
						onClick={() => discard.mutate(undefined)}
						disabled={discard.isPending}
					>
						Discard
					</Button>
				</div>
			) : null}

			<div className="absolute top-3 left-3 z-10 flex items-center gap-2">
				<ToolbarItems
					items={tools}
					orientation="horizontal"
					className="rounded-sm border bg-card p-1 shadow-sm"
				/>
				<span className="rounded-sm border bg-card px-2.5 py-1.5 text-meta text-muted-foreground shadow-sm">
					{tool === "stitch" ? (
						<>
							<span className="font-medium text-foreground">
								Declare a stitch
							</span>{" "}
							— drag a type onto a type in another model
						</>
					) : (
						<>
							<span className="font-medium text-foreground">Select</span> — drag
							a frame to move it
						</>
					)}
				</span>
			</div>

			{refusal ? (
				<div className="-translate-x-1/2 absolute top-3 left-1/2 z-10 max-w-md rounded-sm border border-destructive/40 bg-card px-3 py-1.5 text-meta shadow-sm">
					<span className="text-destructive">Not a stitch. </span>
					<span className="text-muted-foreground">{refusal}</span>
				</div>
			) : null}

			<DeclareStitchDialog
				kind={declaring?.kind ?? null}
				username={username}
				graphSlug={graphSlug}
				sourceKey={declaring?.sourceKey}
				targetKey={declaring?.targetKey}
				onClose={() => setDeclaring(null)}
			/>

			<AllModelsLegend
				frames={frames}
				stitchCount={build.stitchCount}
				stagedCount={build.stagedCount}
				unresolved={build.unresolvedStitches}
				unpublished={unpublished}
				onOpenModel={onOpenModel}
			/>
		</div>
	);
}

function AllModelsLegend({
	frames,
	stitchCount,
	stagedCount,
	unresolved,
	unpublished,
	onOpenModel,
}: {
	frames: readonly ModelFrame[];
	stitchCount: number;
	stagedCount: number;
	unresolved: number;
	unpublished: number;
	onOpenModel?: (modelId: string) => void;
}) {
	return (
		<>
			<div className="absolute bottom-3 left-3 z-10 max-w-[260px] rounded-sm border bg-card p-2 shadow-sm">
				<Legend orientation="column">
					{frames.map((t, i) => (
						<LegendItem
							key={t.modelId}
							color={hueTokenForIndex(i)}
							label={
								onOpenModel ? (
									<button
										type="button"
										className="truncate hover:underline"
										onClick={() => onOpenModel(t.modelId)}
									>
										{t.name}
									</button>
								) : (
									t.name
								)
							}
							count={
								t.versionId ? (
									t.nodeTypes.length
								) : (
									<span className="text-muted-foreground">not published</span>
								)
							}
						/>
					))}
					<LegendItem
						kind="dashed"
						label="anchor — the same entity"
						color="var(--muted-foreground)"
					/>
					<LegendItem
						kind="arrow"
						label="relationship — records from a dataset"
						color="var(--muted-foreground)"
					/>
				</Legend>
			</div>

			<div className="absolute top-3 right-3 z-10 flex items-center gap-2">
				<Badge variant="soft" tone="muted" size="xs">
					{frames.length} models
				</Badge>
				<Badge variant="soft" tone="success" size="xs">
					{stitchCount - stagedCount} stitches
				</Badge>
				{stagedCount > 0 ? (
					<Badge variant="soft" tone="warning" size="xs">
						{stagedCount} staged
					</Badge>
				) : null}
				{unpublished > 0 ? (
					<Badge variant="soft" tone="warning" size="xs">
						{unpublished} not published
					</Badge>
				) : null}
				{/* A stitch that binds a version this canvas is not drawing is not a
				    stitch that vanished — it is one whose version needs reviewing (ST16). */}
				{unresolved > 0 ? (
					<Badge variant="soft" tone="warning" size="xs">
						{unresolved} point at other versions
					</Badge>
				) : null}
			</div>
		</>
	);
}
