/**
 * What the person selects on a board goes to the assistant as chips above its
 * composer: each selected node, labelled as the canvas labels it. Selecting
 * again replaces the node chips; clearing the selection takes them out. A
 * selection of more than a few nodes adds none: that is not a question about
 * one thing.
 *
 *     <SelectionChips id={canvasRef(board.id, panel.id)} />
 */
import { EXPLORER_IDS } from "@invana/canvas-ui";
import { useBoardCanvas } from "@invana/canvas-ui/boards";
import {
	type ClickSelectBehaviour,
	type GraphLayer,
	readableLabel,
} from "@invana/graph";
import { useEffect, useRef } from "react";
import { useAssistant } from "@/assistant/AssistantProvider";
import type { ContextChip } from "@/assistant/conversation";

/** Most nodes one selection adds as chips. */
export const MOST_SELECTED_CHIPS = 5;

export function SelectionChips({ id }: { id: string }) {
	const canvas = useBoardCanvas(id);
	const assistant = useAssistant();
	const { addChip, removeChip } = assistant;
	// What this canvas's last selection added, so the next one replaces it.
	const added = useRef<string[]>([]);

	useEffect(() => {
		const select = canvas?.behaviours.get(EXPLORER_IDS.clickSelect) as
			| ClickSelectBehaviour
			| undefined;
		const store = canvas?.layers.get<GraphLayer>(EXPLORER_IDS.graph)?.store;
		if (!select || !store) return;
		const off = select.events.on("selection:change", ({ shapeIds }) => {
			for (const chipId of added.current) removeChip(chipId);
			added.current = [];
			if (!shapeIds.length || shapeIds.length > MOST_SELECTED_CHIPS) return;
			for (const nodeId of shapeIds) {
				const node = store.getNode(nodeId);
				if (!node) continue;
				const chip: ContextChip = {
					kind: "node",
					ref: nodeId,
					label: `${node.type} · ${readableLabel(node)}`,
				};
				added.current.push(`${chip.kind}:${chip.ref}`);
				addChip(chip, false);
			}
		});
		return () => {
			if (typeof off === "function") off();
		};
	}, [canvas, addChip, removeChip]);
	return null;
}
