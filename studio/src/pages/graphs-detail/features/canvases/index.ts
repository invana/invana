/**
 * Canvases' public surface — the page host, and the canvas record behind a tab
 * (4.2 [canvases]).
 *
 * This file is the border (code-shape.md §4.1). The host in `mainSection` is one
 * `CanvasPagesViewPanel`, and the six kinds in it are owned by three modules
 * (canvases.md CV7) — so this folder exports the host and the `data` page body,
 * and takes the others as page kinds rather than importing them.
 */

export { DataCanvasPage } from "@/pages/graphs-detail/features/canvases/DataCanvasPage";
export type {
	CanvasPageHandle,
	CanvasPageProps,
} from "@/pages/graphs-detail/features/canvases/DataCanvasPage";

export { CanvasFormDialog } from "@/pages/graphs-detail/features/canvases/CanvasFormDialog";

// The two CV6 cards whose subject is the record — History and Rename
// (canvases.md CV8).
export { CanvasHistoryPanel } from "@/pages/graphs-detail/features/canvases/CanvasHistoryPanel";

export { useCanvasStates } from "@/pages/graphs-detail/features/canvases/useCanvasStates";
export type { CanvasSlice } from "@/pages/graphs-detail/features/canvases/useCanvasStates";

export {
	STATE_THUMB_MAX_EDGE,
	captureBanner,
} from "@/pages/graphs-detail/features/canvases/captureBanner";

export {
	BOARD_KINDS,
	CANVAS_KINDS,
	DECLARED_KINDS,
	boardPageId,
	clickBehaviour,
	declaredPage,
	specFor,
} from "@/pages/graphs-detail/features/canvases/canvasKinds";
export type {
	BoardKind,
	BoardKindSpec,
	CanvasKind,
	CanvasKindSpec,
	ClickBehaviour,
	DeclaredKind,
	DeclaredKindSpec,
} from "@/pages/graphs-detail/features/canvases/canvasKinds";
