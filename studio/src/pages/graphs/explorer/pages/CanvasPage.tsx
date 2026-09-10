/**
 * One canvas, and everything that belongs to it.
 *
 * The Explorer's main region is a **page host**: a session canvas, a model
 * canvas and a work canvas are three kinds of page, not three branches of a
 * ternary (`docs/for-developers/building-studio/the-shell.md`). This is the
 * first kind — a session's canvas with its tab strip, its overlays and the
 * dialogs that act on it.
 *
 * It owns the state that is about **this canvas and nothing else**: which
 * overlays are open, which vertex is being fine-tuned, which tab is being
 * renamed. State the shell's own regions still read — the contents the
 * inspector shows, the selection, the styling — stays above and arrives as
 * props. Moving that down is what turns this from one instance into one per
 * open canvas, and it is deliberately the next step rather than this one.
 */

import type {
	GraphCanvas as GraphCanvasEngine,
	GraphData,
} from "@invana/graph";
import { useCallback, useMemo, useState } from "react";
import type { InteractionRef } from "../../../../services/telemetry/tracer";
import type { CanvasStyling } from "../../../../types/canvas";
import type {
	ExpandRequest,
	NeighborExpandResponse,
} from "../../../../types/traversal";
import { RendererCapabilityBanner } from "../../components/RendererCapabilityBanner";
import { CanvasFormDialog } from "../components/CanvasFormDialog";
import { CanvasHistoryPanel } from "../components/CanvasHistoryPanel";
import { type CanvasTab, CanvasTabsBar } from "../components/CanvasTabsBar";
import { ExpandFineTunePanel } from "../components/ExpandFineTunePanel";
import type {
	CanvasBackend,
	ExpandMenuHandlers,
	ExpandMenuSchema,
} from "../components/ExplorerCanvas";
import { ExplorerCanvas } from "../components/ExplorerCanvas";
import { SessionTutorialModal } from "../components/SessionTutorialModal";
import { type StyleTypeInfo, StylingPanel } from "../components/StylingPanel";

export interface CanvasPageProps {
	username: string;
	graphSlug: string;
	/** The canvas this page draws. Null while none is open. */
	canvasId: string | null;

	/** The strip. Replaced by `CanvasPagesViewPanel` once each canvas owns its
	 *  own engine — until then the page host is still one instance. */
	tabs: CanvasTab[];
	onSelectTab: (id: string) => void;
	onCloseTab: (id: string) => void;
	onNewTab: () => void;
	isCreatingTab: boolean;
	/** Resolve a tab's session, for the rename dialog. */
	sessionIdForTab: (canvasId: string) => string | null;
	sessionTitle: (sessionId: string) => string;
	onRenameSession: (id: string, title: string) => Promise<unknown>;

	/** What `<GraphLayer data>` is seeded with. */
	seedData: GraphData;
	magnet: boolean;
	backend: CanvasBackend;
	styling: CanvasStyling;
	styleTypes: { nodeTypes: StyleTypeInfo[]; edgeTypes: StyleTypeInfo[] };
	onStylingChange: (next: CanvasStyling) => void;

	onReady: (canvas: GraphCanvasEngine | null) => void;
	onViewTargetChange: (id: string | null) => void;
	onShowDetail: (id: string) => void;
	interactionRef?: InteractionRef;

	/** Node-expand. `onOpenFineTune` is supplied here, not by the caller — the
	 *  panel it opens is this page's. */
	expand: Omit<ExpandMenuHandlers, "onOpenFineTune">;
	expandSchema: ExpandMenuSchema | null;
	propertyKeys: string[];
	onExpand: (req: ExpandRequest) => Promise<NeighborExpandResponse | null>;

	/** Version history (canvases.md). Forking closes the panel, so the page does
	 *  it rather than reaching up for a setter. */
	onFork: (stateId: string) => void;
	isForking: boolean;
	onSave: () => void;
	isSaving: boolean;

	inspectorClosed: boolean;
	onToggleInspector: () => void;

	/** Auto-open the tutorial on a user's very first session. */
	tutorialSeen: boolean;
	onTutorialSeen: () => void;
}

export function CanvasPage({
	username,
	graphSlug,
	canvasId,
	tabs,
	onSelectTab,
	onCloseTab,
	onNewTab,
	isCreatingTab,
	sessionIdForTab,
	sessionTitle,
	onRenameSession,
	seedData,
	magnet,
	backend,
	styling,
	styleTypes,
	onStylingChange,
	onReady,
	onViewTargetChange,
	onShowDetail,
	interactionRef,
	expand,
	expandSchema,
	propertyKeys,
	onExpand,
	onFork,
	isForking,
	onSave,
	isSaving,
	inspectorClosed,
	onToggleInspector,
	tutorialSeen,
	onTutorialSeen,
}: CanvasPageProps) {
	// Overlays. Each is about this canvas, so each lives with it.
	const [stylingOpen, setStylingOpen] = useState(false);
	const [historyOpen, setHistoryOpen] = useState(false);
	const [tutorialOpen, setTutorialOpen] = useState(!tutorialSeen);
	const [editingCanvasId, setEditingCanvasId] = useState<string | null>(null);
	const [fineTuneVertex, setFineTuneVertex] = useState<string | null>(null);

	const editingSessionId = editingCanvasId
		? sessionIdForTab(editingCanvasId)
		: null;

	// The fine-tune panel is this page's, so the handler that opens it is too —
	// the caller supplies the rest of the expand menu and never this key.
	const expandHandlers = useMemo<ExpandMenuHandlers>(
		() => ({ ...expand, onOpenFineTune: setFineTuneVertex }),
		[expand],
	);

	// A fork opens a *different* canvas, so the panel that offered it is done.
	const handleFork = useCallback(
		(stateId: string) => {
			setHistoryOpen(false);
			onFork(stateId);
		},
		[onFork],
	);

	const closeTutorial = useCallback(() => {
		onTutorialSeen();
		setTutorialOpen(false);
	}, [onTutorialSeen]);

	return (
		<div className="flex h-full w-full flex-col overflow-hidden">
			<CanvasTabsBar
				tabs={tabs}
				activeId={canvasId}
				onSelect={onSelectTab}
				onClose={onCloseTab}
				onEdit={setEditingCanvasId}
				onNew={onNewTab}
				isCreating={isCreatingTab}
				onHelp={() => setTutorialOpen(true)}
				onStyle={() => setStylingOpen((o) => !o)}
				onHistory={() => setHistoryOpen((o) => !o)}
				inspectorClosed={inspectorClosed}
				onToggleInspector={onToggleInspector}
			/>
			<div className="relative min-h-0 w-full flex-1 overflow-hidden">
				<RendererCapabilityBanner />
				<ExplorerCanvas
					data={seedData}
					onReady={onReady}
					onViewTargetChange={onViewTargetChange}
					magnet={magnet}
					interactionRef={interactionRef}
					backend={backend}
					expand={expandHandlers}
					onShowDetail={onShowDetail}
					styling={styling}
				/>
				<StylingPanel
					open={stylingOpen}
					onClose={() => setStylingOpen(false)}
					nodeTypes={styleTypes.nodeTypes}
					edgeTypes={styleTypes.edgeTypes}
					styling={styling}
					onChange={onStylingChange}
				/>
				<CanvasHistoryPanel
					open={historyOpen}
					onClose={() => setHistoryOpen(false)}
					username={username}
					graphSlug={graphSlug}
					canvasId={canvasId}
					onFork={handleFork}
					isForking={isForking}
					onSave={onSave}
					isSaving={isSaving}
				/>
				{fineTuneVertex && (
					<ExpandFineTunePanel
						open
						vertexId={fineTuneVertex}
						schema={expandSchema}
						propertyKeys={propertyKeys}
						onClose={() => setFineTuneVertex(null)}
						onExpand={onExpand}
					/>
				)}
			</div>
			<CanvasFormDialog
				open={editingCanvasId !== null}
				username={username}
				graphSlug={graphSlug}
				canvasId={editingCanvasId}
				sessionId={editingSessionId}
				sessionTitle={editingSessionId ? sessionTitle(editingSessionId) : ""}
				onRenameSession={onRenameSession}
				onClose={() => setEditingCanvasId(null)}
			/>
			<SessionTutorialModal open={tutorialOpen} onClose={closeTutorial} />
		</div>
	);
}
