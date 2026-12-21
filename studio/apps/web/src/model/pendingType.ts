/**
 * The node tool's pending type: the board's flow from `md.node-tool`. A click
 * with the tool adds a pending card where it landed and the board opens a
 * name field over it; Enter stages the type in that model's draft (the same
 * `add-node` edit the New node type dialog makes), Esc takes the card away.
 *
 * | Board call | Here |
 * |---|---|
 * | `addType.onPlace` | `place(model, at)` adds the pending card, returns `{ id }` |
 * | `addType.onName` | `name(id, name)` stages the type; the engine's problem message when it refuses, or, with no answer, what the engine's health check settles on |
 * | `addType.onDrop` | `drop(id)` takes the pending card away |
 * | `addType.onIcon` | `icon(id, icon)` draws the icon picked while naming on the pending card |
 *
 * The icon is the type's look, outside the draft: once the type is staged its
 * icon is set by its new key (`PUT …/types/{key}/icon`). A failed set leaves the
 * staged type with the hexagon and the problem in `iconError`.
 *
 * The pending card stays, named, until the board's data has the staged type,
 * so it never blinks out while the model reloads; then `onStaged` names it
 * (the page selects it, so its card opens). A model with no draft gets one
 * first, as every first change does.
 */

import { typeIconId } from "@invana/canvas-ui";
import type { GraphData } from "@invana/graph";
import { useEffect, useState } from "react";
import { problemWordsWhenKnown } from "@/app/Disconnected";
import { drawnVersion } from "./board";
import { newNodeType } from "./newNodeType";
import { type ModelInfo, useDraft, useSetTypeIcon } from "./queries";

/** A type placed with the node tool, not yet staged. */
export interface PendingType {
	/** Its id on the board. */
	id: string;
	/** The model it goes into. */
	model: string;
	/** Where the tool clicked, in world units. */
	at: { x: number; y: number };
	/** The name it was staged under, once it was. */
	named?: string;
	/** The icon picked while naming it, a name of the type icon set. */
	icon?: string;
}

/** What a placed type says until it is named. */
const NAME_IT = "Name it, Enter to keep · Esc to drop";

/**
 * `data` with the pending type's card in it: in its model's frame when the
 * board frames models (`framed`), at the point the tool clicked.
 */
export function withPending(
	data: GraphData,
	pending: PendingType | null,
	models: ModelInfo[],
	framed: boolean,
): GraphData {
	if (!pending) return data;
	const model = models.find((m) => m.name === pending.model);
	const node = {
		id: pending.id,
		type: pending.id,
		position: pending.at,
		...(framed ? { parentId: `model:${pending.model}` } : {}),
		data: {
			label: pending.named ?? "",
			description: NAME_IT,
			...(framed ? { frame: pending.model } : {}),
			hue: model?.hue ?? 1,
			...(pending.icon ? { icon: typeIconId(pending.icon) } : {}),
			properties: [],
		},
	};
	return { ...data, nodes: [...data.nodes, node] } as unknown as GraphData;
}

/**
 * The pending type and the three board calls over it. `onStaged` runs once
 * the board's `models` hold the staged type.
 */
export function usePendingType(
	graph: string,
	models: ModelInfo[],
	onStaged: (model: string, type: string) => void,
) {
	const [pending, setPending] = useState<PendingType | null>(null);
	// The draft of the model the pending type goes into: the dialog's own edit.
	const draft = useDraft(graph, pending?.model ?? "");
	const setIcon = useSetTypeIcon(graph, pending?.model ?? "");
	const [iconError, setIconError] = useState<unknown>(null);

	// Staged and back in the data: the real card takes the pending one's place.
	const into = models.find((m) => m.name === pending?.model);
	const staged =
		pending?.named !== undefined &&
		!!into &&
		(drawnVersion(into)?.node_types ?? []).some(
			(t) => t.name === pending.named,
		);
	useEffect(() => {
		if (!staged || !pending?.named) return;
		setPending(null);
		onStaged(pending.model, pending.named);
	}, [staged, pending, onStaged]);

	return {
		pending,
		place(model: string, at: { x: number; y: number }) {
			const id = `pending:${model}`;
			setPending({ id, model, at });
			return { id };
		},
		iconError,
		async name(
			id: string,
			name: string,
			icon?: string,
		): Promise<string | null> {
			if (pending?.id !== id) return null;
			let model: ModelInfo | null;
			try {
				// The first change to a published model opens its draft, as the type dialogs do; the page says so.
				if (!models.find((m) => m.name === pending.model)?.draft)
					await draft.mutateAsync({ op: "start" });
				model = await draft.mutateAsync({
					op: "add-node",
					body: newNodeType(name),
				});
			} catch (error) {
				return problemWordsWhenKnown(error);
			}
			setPending((p) => (p?.id === id ? { ...p, named: name } : p));
			setIconError(null);
			const key = model?.draft_version?.node_types.find(
				(t) => t.name === name,
			)?.key;
			if (icon && key)
				setIcon.mutate(
					{ key, icon },
					{ onError: (error) => setIconError(error) },
				);
			return null;
		},
		icon(id: string, icon: string | null) {
			setPending((p) => (p?.id === id ? { ...p, icon: icon ?? undefined } : p));
		},
		drop(id: string) {
			setPending((p) => (p?.id === id ? null : p));
		},
	};
}
