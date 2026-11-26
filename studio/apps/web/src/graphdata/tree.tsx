/**
 * The tree column of Model › Graph Data, as props for the kit's `TreeView`:
 *
 * | Hook | Shows |
 * |---|---|
 * | `useRecordsTreeView` | every model's node types, each with its record count |
 * | `useLoadsTreeView` | loads by the model they wrote into and by state |
 *
 * Every row's count is the engine's; each group's header counts the rows under it.
 */
import { dataVar } from "@invana/styling/color";
import type { TreeItem, TreeViewProps } from "@invana/ui";
import { Circle } from "lucide-react";
import type { MouseEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { hueOf } from "@/model/board";
import { modelPaths } from "@/model/paths";
import { groupCounts } from "@/model/shell";
import { type LoadState, useLoadCounts, useRecordCounts } from "./queries";

export const STATES: Record<
	LoadState,
	{ label: string; tone: TreeItem["tone"] }
> = {
	draft: { label: "Draft", tone: "muted" },
	running: { label: "Running", tone: "running" },
	written: { label: "Written", tone: "success" },
	partly: { label: "Partly written", tone: "warning" },
	failed: { label: "Failed", tone: "error" },
	undone: { label: "Undone", tone: "muted" },
};

function useLink() {
	const navigate = useNavigate();
	return (to: string) => ({
		href: to,
		onClick: (_id: string | number, _label: string, event: MouseEvent) => {
			event.preventDefault();
			navigate(to);
		},
	});
}

/** Records: each model's node types, with how many records each holds. */
export function useRecordsTreeView(): TreeViewProps {
	const { graph = "", model = "", type = "" } = useParams();
	const counts = useRecordCounts(graph).data ?? [];
	const link = useLink();
	const items: TreeItem[] = counts.map((c) => ({
		id: `${c.model}:${c.type}`,
		label: c.type,
		group: c.model,
		icon: (
			<Circle
				aria-hidden
				className="size-3 shrink-0"
				style={{ color: dataVar(hueOf(c.model)) }}
			/>
		),
		meta: c.count.toLocaleString(),
		...link(modelPaths.records(graph, c.model, c.type)),
	}));
	return {
		variant: "column",
		items,
		searchable: true,
		searchPlaceholder: "Filter types",
		groupMeta: groupCounts(items, "type"),
		activeId: model && type ? `${model}:${type}` : undefined,
	};
}

/** Loads: by the model they wrote into and by state; each row filters the list. */
export function useLoadsTreeView(): TreeViewProps {
	const { graph = "" } = useParams();
	const [search] = useSearchParams();
	const counts = useLoadCounts(graph).data;
	const link = useLink();
	const at = (query: string) =>
		link(`${modelPaths.loads(graph)}${query ? `?${query}` : ""}`);
	const items: TreeItem[] = [
		...Object.entries(counts?.by_model ?? {}).map(([name, n]) => ({
			id: `model:${name}`,
			label: name,
			group: "Into",
			meta: n.toLocaleString(),
			...at(`model=${encodeURIComponent(name)}`),
		})),
		...Object.entries(counts?.by_state ?? {}).map(([state, n]) => ({
			id: `state:${state}`,
			label: STATES[state as LoadState]?.label ?? state,
			group: "State",
			tone: STATES[state as LoadState]?.tone,
			meta: n.toLocaleString(),
			...at(`state=${state}`),
		})),
	];
	const model = search.get("model");
	const state = search.get("state");
	return {
		variant: "column",
		items,
		searchable: true,
		searchPlaceholder: "Filter loads",
		groupMeta: {
			...groupCounts(
				items.filter((i) => i.group === "Into"),
				"model",
			),
			...groupCounts(
				items.filter((i) => i.group === "State"),
				"state",
			),
		},
		activeId: model ? `model:${model}` : state ? `state:${state}` : undefined,
	};
}
