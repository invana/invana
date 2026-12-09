/**
 * Right-click › **World around this node**: a board's node menu offers a new
 * World grown from the node, and opens the World dialog on Neighbourhood with
 * the node as the seed. Saving keeps the board in its World and says so, with
 * Switch to it and Open its page.
 *
 * | Piece | Does |
 * |---|---|
 * | `WORLD_AROUND_MENUS` | the row after Collapse, `World around {label}…`, given to `AppPanelsProvider` |
 * | `WorldAroundCommand` | registers the row's command on one board canvas; disabled for a type with no key |
 * | `useSeedOf` | a node → its seed: model, type, key and value, and the edge types offered first |
 * | `WorldAroundSaved` | the line under the board after a save |
 *
 * The seed is the node's key as a condition (`code = DUB`): a World stores its
 * rule, never a record's id. Through starts on the edge types from the seed's
 * type to itself (`route`), else every edge type that touches it.
 */
import type { AppMenus } from "@invana/canvas-ui";
import { EXPLORER_IDS } from "@invana/canvas-ui";
import { usePanelApp } from "@invana/canvas-ui/app-panels";
import type { CommandTarget, GraphLayer, GraphNode } from "@invana/graph";
import { Alert, AlertDescription, Button } from "@invana/ui";
import { X } from "lucide-react";
import { useCallback, useEffect } from "react";
import { useNavigate } from "react-router";
import { modelPaths } from "@/model/paths";
import { useGlobalModel } from "@/model/queries";
import type { WorldSeed } from "@/model/worldDraft";
import { worldLabel } from "./toKit";

export const WORLD_AROUND = "invana.world-around";

export const WORLD_AROUND_MENUS: AppMenus = {
	node: [
		{ type: "divider", key: "d-world", after: "collapse" },
		{
			type: "command",
			key: "world-around",
			command: WORLD_AROUND,
			label: "World around {label}…",
			after: "d-world",
		},
	],
};

type SeedOf = (node: GraphNode) => WorldSeed | undefined;

/** A node → the seed a World around it starts from; `undefined` for a type with no key, or a node without its value. */
export function useSeedOf(graph: string): SeedOf {
	const models = useGlobalModel(graph).data?.models;
	return useCallback(
		(node) => {
			const [model, type] = String(node.type ?? "").split(".");
			const version = models?.find((m) => m.name === model)?.active_version;
			const t = version?.node_types.find((n) => n.name === type);
			if (!model || !version || !t || t.abstract) return undefined;
			const key =
				t.properties.find((p) => p.key)?.name ??
				t.inherited.find((i) => i.property.key)?.property.name;
			const value = key
				? (node.data as Record<string, unknown> | undefined)?.[key]
				: undefined;
			if (!key || (typeof value !== "string" && typeof value !== "number"))
				return undefined;
			const edges = version.edge_types;
			const loops = edges.filter((e) => e.source === type && e.target === type);
			const touching = edges.filter(
				(e) => e.source === type || e.target === type,
			);
			const via = (loops.length ? loops : touching).map(
				(e) => `${model}.${e.name}`,
			);
			return { model, type, key, value, via };
		},
		[models],
	);
}

/** Registers the row's command on the board canvas `id` while it is mounted. */
export function WorldAroundCommand({
	id,
	seedOf,
	onPick,
}: {
	id: string;
	seedOf: SeedOf;
	onPick: (seed: WorldSeed) => void;
}) {
	const canvas = usePanelApp(id);
	useEffect(() => {
		const store = canvas?.layers.get<GraphLayer>(EXPLORER_IDS.graph)?.store;
		if (!canvas || !store) return;
		const seedFor = (args: unknown) => {
			const target = (args as { target?: CommandTarget } | undefined)?.target;
			const node =
				target?.kind === "node" && target.id
					? store.getNode(target.id)
					: undefined;
			return node ? seedOf(node) : undefined;
		};
		return canvas.commands.register(WORLD_AROUND, {
			label: "World around this node",
			isEnabled: (_c, args) => seedFor(args) !== undefined,
			run: (_c, args) => {
				const seed = seedFor(args);
				if (seed) onPick(seed);
			},
		});
	}, [canvas, seedOf, onPick]);
	return null;
}

/** The line under the board once a World around a node is saved; the board stays in `world`. */
export function WorldAroundSaved({
	graph,
	name,
	world,
	onSwitch,
	onClose,
}: {
	graph: string;
	name: string;
	world: string | undefined;
	onSwitch: () => void;
	onClose: () => void;
}) {
	const navigate = useNavigate();
	return (
		<Alert
			tone="success"
			role="status"
			className="absolute bottom-3 left-1/2 z-10 flex w-auto -translate-x-1/2 items-center gap-3 shadow-md"
		>
			<AlertDescription className="whitespace-nowrap">
				Saved World <span className="font-semibold">{name}</span> · this board
				stays in {worldLabel(world ?? "default")}
			</AlertDescription>
			<Button size="sm" variant="outline" onClick={onSwitch}>
				Switch to it
			</Button>
			<Button
				size="sm"
				variant="ghost"
				onClick={() => navigate(modelPaths.world(graph, name))}
			>
				Open its page
			</Button>
			<Button size="sm" variant="ghost" onClick={onClose} aria-label="Dismiss">
				<X className="size-3.5" />
			</Button>
		</Alert>
	);
}
