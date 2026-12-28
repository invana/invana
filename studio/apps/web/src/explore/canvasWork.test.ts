import type { GraphCanvas } from "@invana/graph";
import { describe, expect, it, vi } from "vitest";
import { canvasWork, dropsLine, hasWork } from "./DropsWork";
import type { BoardRead } from "./queries";
import { drawnFrom } from "./toKit";

// The kits do not load outside a browser build; the counting needs only the ids of the canvas's parts.
const EXPLORER_IDS = vi.hoisted(() => ({
	graph: "graph",
	edgeThin: "edge-thin",
}));
vi.mock("@invana/canvas-ui", () => ({ EXPLORER_IDS }));
vi.mock("@invana/canvas-ui/app-panels", () => ({}));
vi.mock("@invana/ui", () => ({}));

const read = (read_at: string) =>
	({
		panels: [{ panel: "canvas", status: "ok", read_at, nodes: [], edges: [] }],
	}) as unknown as BoardRead;

describe("an open board's canvas", () => {
	it("keeps its graph when another board opens or is read again, and gets a new one when it is", () => {
		const first = drawnFrom([{ board: "a", read: read("10:00") }], new Map());
		const opened = drawnFrom(
			[
				{ board: "a", read: read("10:00") },
				{ board: "b", read: read("10:01") },
			],
			first,
		);
		const refreshed = drawnFrom(
			[
				{ board: "a", read: read("10:00") },
				{ board: "b", read: read("10:02") },
			],
			opened,
		);

		const graph = first.get("a:canvas")?.graph;
		expect(graph).toBeDefined();
		expect(opened.get("a:canvas")?.graph).toBe(graph);
		expect(refreshed.get("a:canvas")?.graph).toBe(graph);
		expect(refreshed.get("b:canvas")?.graph).not.toBe(
			opened.get("b:canvas")?.graph,
		);
	});
});

describe("what a refresh drops", () => {
	/** A canvas of 600 edges, `byViewer` hidden by the viewer and `byZoom` by the zoomed-out thinning. */
	function engines(byViewer: number, byZoom: number) {
		let thinned = byZoom;
		const thinning = {
			enabled: true,
			disable() {
				this.enabled = false;
				thinned = 0;
			},
			enable() {
				this.enabled = true;
				thinned = byZoom;
			},
		};
		const store = {
			nodeCount: () => 25,
			edgeCount: () => 600,
			hiddenNodeCount: () => 0,
			hiddenEdgeCount: () => byViewer + thinned,
		};
		const canvas = {
			layers: {
				get: (id: string) => (id === EXPLORER_IDS.graph ? { store } : null),
			},
			behaviours: {
				get: (id: string) =>
					id === EXPLORER_IDS.edgeThin ? thinning : undefined,
			},
		} as unknown as GraphCanvas;
		return { map: { current: new Map([["a", canvas]]) }, thinning };
	}
	const refs = [{ id: "a", nodes: 25, edges: 600 }];

	it("counts the edges the viewer hid, never those thinned by zooming out", () => {
		const { map, thinning } = engines(2, 500);
		expect(canvasWork(map, refs).hiddenEdges).toBe(2);
		expect(thinning.enabled).toBe(true);
		expect(hasWork(canvasWork(engines(0, 500).map, refs))).toBe(false);
	});

	it("is named by kind", () => {
		const none = { expanded: 0, expandedEdges: 0, hidden: 0, hiddenEdges: 0 };
		expect(
			dropsLine({ ...none, expanded: 25, expandedEdges: 25, hidden: 2 }),
		).toBe("Drops 25 expanded nodes and 2 hidden.");
		expect(
			dropsLine({ ...none, expanded: 25, hidden: 2, hiddenEdges: 1 }),
		).toBe("Drops 25 expanded nodes, 2 hidden nodes and 1 hidden edge.");
		expect(dropsLine({ ...none, expandedEdges: 1 })).toBe(
			"Drops 1 expanded edge.",
		);
	});
});
