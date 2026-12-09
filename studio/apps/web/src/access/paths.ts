/** Where the Access product's pages are: install-wide, outside any Graph. */

export type PolicyTab = "models" | "files" | "tools" | "attached";

export const accessPaths = {
	home: () => "/access",
	policies: (graph?: string) =>
		`/access/policies${graph ? `?graph=${encodeURIComponent(graph)}` : ""}`,
	/** A policy, at one of its tabs. */
	policy: (id: string, tab?: PolicyTab) =>
		`/access/policies/${id}${tab && tab !== "models" ? `?tab=${tab}` : ""}`,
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
