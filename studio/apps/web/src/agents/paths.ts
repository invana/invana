/** Where the Agents product's pages are: install-wide, outside any Graph. */

export type AgentTab = "instructions" | "skills" | "access" | "llm" | "runs";

export const agentPaths = {
	agents: () => "/agents",
	agent: (id: string, tab?: AgentTab) =>
		`/agents/${id}${tab && tab !== "instructions" ? `?tab=${tab}` : ""}`,
	runs: (agent?: string) =>
		`/agents/runs${agent ? `?agent=${encodeURIComponent(agent)}` : ""}`,
	run: (id: string) => `/agents/runs/${id}`,
};
