// ─────────────────────────────────────────────────────────────────────────────
// Graph container types (docs/for-developers/modules/identity-and-access/spec.md)
//
// `Graph` is the primary container (was Workspace + Mission). It has a 1:1
// `GraphConnection` child. URLs: /u/{owner_username}/{slug}.
// ─────────────────────────────────────────────────────────────────────────────

export type GraphContainerStatus = "active" | "archived";

export interface SetupSectionState {
	/** Whether the thing the section asks for exists. The engine reads this off
	 *  the facts, not off a stored checklist
	 *  (docs/for-developers/modules/connect-and-model/spec.md CM8). */
	done: boolean;
	/** When the fact came into being, where a timestamp exists — the connection
	 *  row, the first succeeded import, the first skill. Null when the schema
	 *  records no time for it (instructions written before the stamp existed). */
	completed_at?: string | null;
	/** Set only on an optional section a person chose to pass over (CM9). */
	skipped_at?: string | null;
}

export type SetupState = Partial<
	Record<
		"graph_info" | "instructions" | "skills" | "datasets",
		SetupSectionState
	>
>;

export interface Graph {
	id: string;
	slug: string;
	name: string;
	description: string | null;
	instructions: string | null;
	objectives: string | null;
	success_criteria: string | null;
	setup_state: SetupState;
	status: GraphContainerStatus;
	owner_id: string;
	owner_username: string;
	member_count: number;
	has_connection: boolean;
	/**
	 * The outermost bound
	 * (docs/for-developers/modules/agents/features/concurrency-and-contention.md).
	 *
	 * A budget bounds one agent's spend; this bounds the Graph. Ten agents, each
	 * inside its own ceiling, are still ten concurrent query loads and ten claims
	 * on one provider's rate limit.
	 */
	max_concurrent_thinkings: number;
	/** `queue` waits for a slot; `refuse` says so immediately. */
	concurrency_policy: "queue" | "refuse";
	created_at: string;
	updated_at: string;
}

/** What is running in a Graph and what is waiting behind it (C8). */
export interface GraphContention {
	ceiling: number;
	policy: "queue" | "refuse";
	running: string[];
	queued: {
		thinking_id: string;
		position: number;
		triggered_by: string;
		queued_at: string;
	}[];
	running_count: number;
	queued_count: number;
}

export interface GraphCreate {
	name: string;
	slug: string;
	instructions?: string | null;
}

export interface GraphUpdate {
	name?: string;
	description?: string | null;
	instructions?: string | null;
	objectives?: string | null;
	success_criteria?: string | null;
	status?: GraphContainerStatus;
	max_concurrent_thinkings?: number;
	concurrency_policy?: "queue" | "refuse";
}

export interface GraphListResponse {
	items: Graph[];
	total: number;
}

export type SetupSection =
	| "graph_info"
	| "instructions"
	| "skills"
	| "datasets";
export const SETUP_SECTIONS: readonly SetupSection[] = [
	"graph_info",
	"instructions",
	"skills",
	"datasets",
] as const;
export const SETUP_REQUIRED: readonly SetupSection[] = [
	"graph_info",
	"instructions",
] as const;
export const SETUP_SKIPPABLE: readonly SetupSection[] = [
	"skills",
	"datasets",
] as const;

/** Where one setup section stands: the thing exists, it was passed over, or
 *  neither. Skipping only applies to an optional section (CM9). */
export type SetupSectionStatus = "done" | "skipped" | "todo";

export function setupSectionStatus(
	state: SetupSectionState | undefined,
): SetupSectionStatus {
	if (state?.done) return "done";
	if (state?.skipped_at) return "skipped";
	return "todo";
}

/**
 * Mirror of the engine's `is_setup_complete` guard (graphs/services.py): a
 * graph is query-ready only once every REQUIRED section is `done`. Surfaces
 * (Explorer, Modeller) use this to gate before the engine 409s with
 * `graph_setup_incomplete`.
 */
export function isSetupComplete(graph: Graph): boolean {
	return SETUP_REQUIRED.every((s) => !!graph.setup_state?.[s]?.done);
}

// ─────────────────────────────────────────────────────────────────────────────
// GraphConnection types
//
// 1:1 child of `Graph`. Carries DB binding details (URI, driver, encrypted
// auth) and runtime health. Edited via /u/:username/:graphSlug/connection.
// ─────────────────────────────────────────────────────────────────────────────

export type GraphConnectionStatus =
	| "CONNECTING"
	| "ACTIVE"
	| "ERROR"
	| "INACTIVE";

export const CONNECTOR_OPTIONS = [
	{ label: "Neo4j", value: "invana_neo4j.connector.Neo4jConnector" },
	{ label: "Memgraph", value: "invana_memgraph.connector.MemgraphConnector" },
	{
		label: "ArcadeDB (Cypher)",
		value: "invana_arcadedb.connector.ArcadeDBCypherConnector",
	},
	{
		label: "JanusGraph",
		value: "invana_janusgraph.connector.JanusGraphConnector",
	},
	{
		label: "Amazon Neptune",
		value: "invana_neptune.connector.NeptuneConnector",
	},
	{
		label: "TinkerGraph",
		value: "invana_tinkergraph.connector.TinkerGraphConnector",
	},
] as const;

export type ConnectorClass = (typeof CONNECTOR_OPTIONS)[number]["value"];

// "cypher" | "gremlin" — the subset of capabilities Studio's query-language
// selector understands. Empty/missing means "no constraint reported"; UI
// falls back to allowing all supported languages.
export type QueryLanguage = "cypher" | "gremlin";

export interface GraphConnectionRead {
	id: string;
	graph_id: string | null;
	uri: string;
	connector_class: string;
	// Which database on the server this Graph reads (docs/for-developers/modules/connect-and-model/features/connect-a-database.md CD8).
	// Null means the connector's own default — never an invented name.
	database: string | null;
	read_only: boolean;
	status: GraphConnectionStatus;
	last_health_check_at: string | null;
	latency_ms: number | null;
	model_id: string | null;
	created_at: string;
	updated_at: string;
	// Connector-reported capabilities resolved server-side. `capabilities`
	// is the full set (cypher, gremlin, vector_search, fulltext_index, …);
	// `query_languages` is the cypher/gremlin subset used to drive the
	// Explorer's language picker.
	capabilities: string[];
	query_languages: QueryLanguage[];
	// Backend property-type capabilities + version compatibility (docs/for-developers/modules/graph-connectors/features/capabilities.md).
	// `supported_property_types` drives the modeller's property-type dropdowns;
	// the version/compatibility fields drive the read-only safety valve + banner.
	supported_property_types: string[];
	server_version: string | null;
	server_version_source: "detected" | "declared" | null;
	compatibility_status: CompatibilityStatus;
	version_acknowledged: boolean;
	tested_version_range: string | null;
	effective_read_only: boolean;
}

// How the detected/declared DB version relates to the connector's tested window.
export type CompatibilityStatus =
	| "supported"
	| "untested"
	| "unsupported"
	| "unknown";

export interface GraphConnectionCreate {
	uri: string;
	connector_class: string;
	// Blank/null means "the connector's default". Unlike `auth`, a blank value is
	// never read as "unchanged" — it clears the stored name (CD8).
	database?: string | null;
	// Empty object means "keep existing credentials" on PUT-edit (server treats
	// falsy auth as no-op). On create, send {username, password}.
	auth: { username: string; password: string } | Record<string, never>;
	read_only: boolean;
	// Optional manually-declared DB version (docs/for-developers/modules/graph-connectors/features/capabilities.md) — fallback when the backend
	// can't be auto-detected. Auto-detection on connect overrides it; omit/blank
	// to rely on detection.
	server_version?: string | null;
}
