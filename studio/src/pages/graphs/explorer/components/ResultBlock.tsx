import { Button } from "@invana/ui";
import { Network } from "lucide-react";
import type { QueryResponse } from "../../../../types/query";
import { ResultsTable } from "./ResultsTable";

// Renders an assistant reply's result inline in the thread (docs/for-developers/modules/ask/features/the-answer-surface.md): a windowed
// table for tabular results; a graph result is an offer on the reply's own line
// instead (see `LoadToCanvasAction`) — the counts it used to box up are already
// in the reply text and the Project step above it.
// Results are transient (held in the page, re-fetched by re-run) — docs/for-developers/modules/ask/spec.md.

export interface ResultBlockProps {
	result: QueryResponse | null | undefined;
}

export function ResultBlock({ result }: ResultBlockProps) {
	if (!result) return null;

	if (result.result_type === "tabular") {
		if (!result.rows || result.rows.length === 0) return null;
		return <ResultsTable rows={result.rows} />;
	}

	return null;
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
