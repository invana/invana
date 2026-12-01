/**
 * The engine's two expand reads as the canvas's `ExpandSource`: the right-click menu's Expand along rows and its
 * pages of neighbours, each inside the board's World.
 *
 * | Canvas asks | Engine read |
 * |---|---|
 * | `options(canvasId, nodeId)` | `GET …/nodes/{id}/expand?world=` — one row per edge type or stitch and direction, counted |
 * | `neighbours({ nodeId, direction, via, after, limit })` | `GET …/nodes/{id}/neighbours?world=&via=&direction=&after=&limit=` |
 * | `name(via)` | the edge type without its model: `route`, not `AirRoutes.route` |
 *
 * The canvas draws the menu, adds each page and keeps what each expand added for Collapse; nothing is written.
 */
import type { ExpandSource } from "@invana/canvas-ui/app-panels";
import { useMemo } from "react";
import { api } from "@/app/session";
import { shortNames } from "./shortNames";
import { graphFrom } from "./toKit";

async function unwrap<T>(
	call: Promise<{ data?: T; error?: unknown }>,
): Promise<T> {
	const { data, error } = await call;
	if (error !== undefined) throw error;
	return data as T;
}

/** The expand reads for `graph` in `world`; stable while both are. */
export function useExpandSource(
	graph: string,
	world: string | undefined,
): ExpandSource {
	return useMemo(() => {
		const query = world ? { world } : {};
		return {
			name: (via) => shortNames(via, "").name,
			options: async (_canvasId, nodeId) => {
				const rows = await unwrap(
					api.GET("/api/graphs/{graph}/nodes/{node_id}/expand", {
						params: { path: { graph, node_id: nodeId }, query },
					}),
				);
				return rows.map((r) => ({
					...shortNames(r.via, r.to),
					via: r.via,
					direction: r.direction,
					count: r.count,
					stitch: r.stitch,
				}));
			},
			neighbours: async ({ nodeId, direction, via, after, limit }) => {
				const read = await unwrap(
					api.GET("/api/graphs/{graph}/nodes/{node_id}/neighbours", {
						params: {
							path: { graph, node_id: nodeId },
							query: {
								...query,
								direction,
								after,
								limit,
								...(via ? { via } : {}),
							},
						},
					}),
				);
				return {
					data: graphFrom(read.nodes, read.edges),
					next: read.next ?? null,
				};
			},
		};
	}, [graph, world]);
}
