/**
 * The tree column of Model › Graph Data, as props for the kit's `TreeView`:
 *
 * | Hook | Shows |
 * |---|---|
 * | `useRecordsTreeView` | every model's node types, each with its record count |
 * | `useLoadsTreeView` | every load, then loads by the model they wrote into and by state |
 *
 * Every row's count is the engine's; each group's header counts the rows under it.
 */
import { dataVar } from "@invana/styling/color";
import type { TreeItem, TreeViewProps } from "@invana/ui";
import { Circle, Upload } from "lucide-react";
import type { MouseEvent } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { useHues } from "@/model/hues";
import { modelPaths } from "@/model/paths";
import { groupCounts, rowIcon } from "@/model/shell";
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
	const hue = useHues(graph);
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
				style={{ color: dataVar(hue(c.model)) }}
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
	const hue = useHues(graph);
	const items: TreeItem[] = [
		{
			id: "all",
			label: "All loads",
			icon: <Upload aria-hidden className="size-3.5 shrink-0" />,
			meta: counts?.total.toLocaleString(),
			...at(""),
		},
		...Object.entries(counts?.by_model ?? {}).map(([name, n]) => ({
			id: `model:${name}`,
			label: name,
			group: "Into",
			icon: rowIcon("model", dataVar(hue(name))),
			meta: n.toLocaleString(),
			...at(`model=${encodeURIComponent(name)}`),
		})),
		// In the order a load goes through, as STATES lists them.
		...(Object.keys(STATES) as LoadState[])
			.filter((state) => counts?.by_state[state])
			.map((state) => ({
				id: `state:${state}`,
				label: STATES[state].label,
				group: "State",
				tone: STATES[state].tone,
				meta: counts?.by_state[state]?.toLocaleString(),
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
		activeId: model ? `model:${model}` : state ? `state:${state}` : "all",
	};
}
