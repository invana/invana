import { describe, expect, it } from "vitest";
import { nodeId, overviewMap, parseNodeId, pathOf } from "./overviewMap";
import type { Overview } from "./queries";

const OVERVIEW: Overview = {
	agents: [
		{
			id: "a1",
			name: "summariser",
			builtin_key: null,
			job_id: "p1",
			sends_to: [{ destination_id: "d1", since: null }],
			status: "blocked",
			refused_runs: 12,
			last_refusal: null,
			refused_runs_since: 0,
			writes: true,
			to_cloud: true,
		},
		{
			id: "a2",
			name: "brief",
			builtin_key: null,
			job_id: null,
			sends_to: [{ destination_id: "d2", since: null }],
			status: "sees_nothing",
			refused_runs: 0,
			last_refusal: null,
			refused_runs_since: 0,
			writes: false,
			to_cloud: false,
		},
	],
	policies: [
		{
			id: "p1",
			name: "Summariser",
			used_as: ["job"],
			builtin: false,
			models: [
				{
					graph: "cases",
					model: "CaseFiles",
					level: "readable",
					field_count: 0,
					fields: [],
				},
			],
			paths: [
				{ connection_id: "s1", path: "cases/**", access: "read" },
				{ connection_id: "s1", path: "**/sealed/**", access: "none" },
			],
			tools: [{ connection_id: "m1", tool: "post", mode: "deny" }],
		},
		{
			id: "p2",
			name: "Cloud safe",
			used_as: ["cap"],
			builtin: false,
			models: [],
			paths: [],
			tools: [],
		},
	],
	destinations: [
		{ id: "d1", name: "cloud-llm", kind: "llm", private: false, cap_id: "p2" },
		{ id: "d2", name: "local-llm", kind: "llm", private: true, cap_id: null },
	],
	graphs: [],
	total: 2,
};

const types = (map: ReturnType<typeof overviewMap>) =>
	Object.fromEntries(map.edges.map((e) => [e.id, e.type]));

describe("overviewMap", () => {
	it("lays the overview into lanes, each link an edge of its type", () => {
		const map = overviewMap(OVERVIEW, "all", (id) =>
			id === "s1" ? "case-store" : undefined,
		);
		expect(map.nodes.map((n) => `${n.lane}:${n.title}`)).toEqual([
			"agents:summariser",
			"agents:brief",
			"jobs:Summariser",
			"reach:CaseFiles",
			"reach:cases/**",
			"reach:**/sealed/**",
			"reach:post",
			"caps:Cloud safe",
			"destinations:cloud-llm",
			"destinations:local-llm",
		]);
		expect(map.nodes.find((n) => n.title === "cases/**")?.subtitle).toBe(
			"case-store",
		);
		expect(Object.values(types(map)).sort()).toEqual([
			"cap",
			"job",
			"model",
			"none",
			"none",
			"read",
			"sends",
			"sends_blocked",
		]);
		const lit = pathOf(map, nodeId("agent", "a1"));
		expect(lit).toContain(nodeId("cap", "p2"));
		expect(lit).not.toContain(nodeId("agent", "a2"));
		expect(parseNodeId(nodeId("destination", "d1"))).toEqual({
			kind: "destination",
			id: "d1",
		});
	});

	it("keeps only what a chip names", () => {
		const blocked = overviewMap(OVERVIEW, "blocked");
		expect(blocked.nodes.some((n) => n.title === "brief")).toBe(false);
		expect(blocked.nodes.some((n) => n.title === "local-llm")).toBe(false);
		const blind = overviewMap(OVERVIEW, "sees_nothing");
		expect(blind.nodes.map((n) => n.title)).toEqual(["brief", "local-llm"]);
		expect(parseNodeId("nothing")).toBeNull();
	});
});
