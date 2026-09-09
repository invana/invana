import { Button } from "@invana/ui";
import { Network } from "lucide-react";
import type { QueryResponse } from "../../../../types/query";
import { emissionsFromResult } from "../lib/emissions";
import { EmissionList } from "./emissions/EmissionCard";

// An assistant reply's result, rendered as the emissions it is
// (docs/for-developers/modules/ask/features/the-answer-surface.md). Every one
// of them goes through the emission card — header over a body (AS8) — rather
// than a bare table under the reply.
//
// A graph result is the one that waits: until it is on the canvas it is an
// offer on the reply's own line (see `LoadToCanvasAction`), because the counts
// are already in the reply sentence and the Project step above it. Once it has
// landed, the subgraph emission states what landed and what it did not replace
// (AS5).
// An emission is held in the page, not read back from the record — a reload
// loses it and re-running the ask brings it back (AS10,
// docs/for-developers/modules/ask/features/the-answer-surface.md).

export interface ResultBlockProps {
	result: QueryResponse | null | undefined;
	/** This reply's graph result is already painted on the canvas. */
	onCanvas?: boolean;
}

export function ResultBlock({ result, onCanvas = false }: ResultBlockProps) {
	const emissions = emissionsFromResult(result, { onCanvas }).filter(
		(e) => e.kind !== "subgraph" || e.onCanvas,
	);
	return <EmissionList emissions={emissions} />;
}

/** The graph result a reply can paint, or `null` when it has nothing to load. */
export function loadableGraph(
	result: QueryResponse | null | undefined,
): QueryResponse | null {
	if (!result || result.result_type !== "graph" || !result.data) return null;
	const { nodes, edges } = result.data;
	return nodes.length === 0 && edges.length === 0 ? null : result;
}

/**
 * "Load to canvas" as a question the reply asks, answered in place: it sits on
 * the reply's own line ("Returned 10 nodes and 0 relationships. [Load to
 * canvas]") rather than in a bordered panel underneath, and once answered the
 * line below records what happened — the same asked / you-answered grammar the
 * clarifying steps use (docs/for-developers/modules/ask/features/streaming-and-the-workflow.md).
 */
export function LoadToCanvasAction({ onLoad }: { onLoad: () => void }) {
	return (
		<Button
			variant="secondary"
			size="sm"
			className="h-6 shrink-0 px-2 font-normal"
			onClick={onLoad}
		>
			<Network className="mr-1.5 h-3.5 w-3.5" />
			Load to canvas
		</Button>
	);
}
