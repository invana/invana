/** Where the Access product's pages are: install-wide, outside any Graph. */

export type PolicyTab = "models" | "files" | "tools" | "attached";

export const accessPaths = {
	home: () => "/access",
	policies: (graph?: string) =>
		`/access/policies${graph ? `?graph=${encodeURIComponent(graph)}` : ""}`,
	/** A policy; with `add`, opened with that model added at Metadata only, unsaved (a hidden model's Fix). */
	policy: (
		id: string,
		tab?: PolicyTab,
		add?: { graph: string; model: string },
	) => {
		const q = new URLSearchParams();
		if (tab && tab !== "models") q.set("tab", tab);
		if (add) {
			q.set("add-graph", add.graph);
			q.set("add-model", add.model);
		}
		const s = q.toString();
		return `/access/policies/${id}${s ? `?${s}` : ""}`;
	},
	/** New policy; from an agent's instructions when `agent` is given. */
	newPolicy: (agent?: string) =>
		`/access/policies/new${agent ? `?agent=${agent}` : ""}`,
	check: (agent?: string, destination?: string) => {
		const q = new URLSearchParams();
		if (agent) q.set("agent", agent);
		if (destination) q.set("destination", destination);
		const s = q.toString();
		return `/access/check${s ? `?${s}` : ""}`;
	},
	activity: () => "/access/activity",
	events: () => "/access/activity/events",
};
