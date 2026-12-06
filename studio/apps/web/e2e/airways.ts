/**
 * The Graph the shared specs read: `e2e-airways`, owned by `e2e`, over the dev
 * TinkerGraph that already holds the airways demo data. It only ever reads
 * that database, and leaves the developer's own `airways` Graph alone.
 */
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";

const API = "http://localhost:8200";
const GREMLIN_URL = "ws://localhost:8183/gremlin";
const MODEL = "AirRoutes";
const LABELS = ["airport", "country", "continent"];
/** A second, tiny model, so a World can list one model and hide the other. Its type reuses a label AirRoutes covers; counts are read per model, so AirRoutes' do not change. */
const SECOND_MODEL = "Continents";
const SECOND_LABELS = ["continent"];
/** The developer's local LM Studio, and the model that takes tools; the four built-ins run on it. */
const LM_STUDIO_URL = process.env.E2E_LMSTUDIO_URL ?? "http://localhost:1234";
export const E2E_LLM_CONNECTION = "e2e-lm-studio";
export const E2E_ASSISTANT_LLM =
	process.env.E2E_ASSISTANT_LLM ?? "qwen/qwen3.6-35b-a3b";

/** Creates whatever of the connection, Graph and published AirRoutes model is missing, as `e2e`. */
export async function ensureAirways() {
	const json = { "content-type": "application/json" };
	const login = await fetch(`${API}/api/auth/login`, {
		method: "POST",
		headers: json,
		body: JSON.stringify({ username: E2E_USER, password: E2E_PASSWORD }),
	});
	const { access_token } = (await login.json()) as { access_token: string };
	const headers = { ...json, authorization: `Bearer ${access_token}` };
	const call = async (
		method: string,
		path: string,
		body?: unknown,
	): Promise<unknown> => {
		const r = await fetch(`${API}${path}`, {
			method,
			headers,
			body: body === undefined ? undefined : JSON.stringify(body),
		});
		if (!r.ok)
			throw new Error(`${method} ${path} → ${r.status} ${await r.text()}`);
		return r.json();
	};

	const graphs = (await call("GET", "/api/graphs")) as { name: string }[];
	if (!graphs.some((g) => g.name === E2E_GRAPH)) {
		const connections = (await call("GET", "/api/connections")) as {
			id: string;
			name: string;
		}[];
		const connection =
			connections.find((c) => c.name === E2E_GRAPH) ??
			((await call("POST", "/api/connections", {
				name: E2E_GRAPH,
				kind: "tinkergraph",
				config: { url: GREMLIN_URL },
			})) as { id: string });
		await call("POST", "/api/graphs", {
			name: E2E_GRAPH,
			connection_id: connection.id,
		});
	}

	const at = `/api/graphs/${E2E_GRAPH}/models`;
	const models = (await call("GET", at)) as { name: string }[];
	if (!models.some((m) => m.name === MODEL)) {
		await call("POST", `${at}/draft-from-data`, {
			name: MODEL,
			labels: LABELS,
		});
	}
	if (!models.some((m) => m.name === SECOND_MODEL)) {
		await call("POST", `${at}/draft-from-data`, {
			name: SECOND_MODEL,
			labels: SECOND_LABELS,
		});
		await call("POST", `${at}/${SECOND_MODEL}/publish`, {
			note: "airways demo",
		});
	}
	// The map panel needs a position: airport carries lat and lon.
	type Version = { node_types: { name: string; key: string; geo?: unknown }[] };
	const model = (await call("GET", `${at}/${MODEL}`)) as {
		active?: unknown;
		draft_version?: Version;
		active_version: Version;
	};
	const version = model.draft_version ?? model.active_version;
	const airport = version.node_types.find((t) => t.name === "airport");
	if (!airport) throw new Error(`${MODEL} has no airport node type`);
	if (!airport.geo) {
		if (!model.draft_version) await call("POST", `${at}/${MODEL}/draft`);
		await call("PATCH", `${at}/${MODEL}/draft/node-types/${airport.key}`, {
			geo: { lat: "lat", lon: "lon" },
		});
	}
	if (!model.active || !airport.geo)
		await call("POST", `${at}/${MODEL}/publish`, { note: "airways demo" });

	// Setup's fourth step is "a board exists": specs make and delete their own boards, so keep one that stays.
	const boards = (await call(
		"GET",
		`/api/graphs/${E2E_GRAPH}/boards`,
	)) as unknown[];
	if (boards.length === 0)
		await call("POST", `/api/graphs/${E2E_GRAPH}/boards`, {
			title: "e2e board",
			world: "default",
			spec: {
				version: 1,
				rows: [
					{
						panels: [
							{
								id: "airports",
								kind: "table",
								title: "Airports",
								source: {
									kind: "plan",
									plan: {
										start: { type: `${MODEL}.airport`, where: [] },
										steps: [],
										limit: 10,
									},
								},
								options: {},
							},
						],
					},
				],
			},
		});

	// The assistant specs think with an LLM the e2e user owns: its own connection to LM Studio, with the LLM switched on.
	const connections = (await call("GET", "/api/connections")) as {
		id: string;
		name: string;
	}[];
	const lm =
		connections.find((c) => c.name === E2E_LLM_CONNECTION) ??
		((await call("POST", "/api/connections", {
			name: E2E_LLM_CONNECTION,
			kind: "lmstudio",
			config: { url: LM_STUDIO_URL },
		})) as { id: string });
	await call("PATCH", `/api/connections/${lm.id}/llms`, {
		llms: { [E2E_ASSISTANT_LLM]: { in_use: true } },
	});

	// The agent owns its LLM: the four built-ins, which the panel talks to on Explore, Model, Access and Agents, think with it.
	const agents = (await call("GET", "/api/agents")) as {
		id: string;
		name: string;
		builtin_key: string | null;
		instructions: string;
	}[];
	for (const builtin of agents.filter((a) => a.builtin_key))
		await call("PUT", `/api/agents/${builtin.id}`, {
			name: builtin.name,
			instructions: builtin.instructions,
			connection_id: lm.id,
			llm: E2E_ASSISTANT_LLM,
		});
}
