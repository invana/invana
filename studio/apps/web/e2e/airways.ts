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
	const call = async (method: string, path: string, body?: unknown) => {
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
			(await call("POST", "/api/connections", {
				name: E2E_GRAPH,
				kind: "tinkergraph",
				config: { url: GREMLIN_URL },
			}));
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
	// The map panel needs a position: airport carries lat and lon.
	const model = await call("GET", `${at}/${MODEL}`);
	const version = model.draft_version ?? model.active_version;
	const airport = version.node_types.find(
		(t: { name: string }) => t.name === "airport",
	);
	if (!airport.geo) {
		if (!model.draft_version) await call("POST", `${at}/${MODEL}/draft`);
		await call("PATCH", `${at}/${MODEL}/draft/node-types/${airport.key}`, {
			geo: { lat: "lat", lon: "lon" },
		});
	}
	if (!model.active || !airport.geo)
		await call("POST", `${at}/${MODEL}/publish`, {});
}
