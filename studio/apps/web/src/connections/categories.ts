/**
 * What a connector's category and capabilities mean on screen: the category's
 * heading, the tabs its connection page has, and how Holds reads. The engine
 * sends every figure; Studio only words and formats them.
 *
 *     tabsFor(connector)   // [{ key: "overview", label: "Overview" }, …]
 *     holds(connection.stats)                    // "3 nodes · 2 relationships"
 */
import type { Connector, Stats } from "./queries";
import { short } from "./status";

export const CATEGORIES: Record<Connector["category"], string> = {
	"graph-database": "Graph databases",
	"sql-database": "SQL databases",
	"document-database": "Document databases",
	files: "Files",
	web: "Web",
	tools: "Tools",
	"llm-provider": "LLM providers",
};

/** Categories in the order the list and the catalog show them. */
export const CATEGORY_ORDER = Object.keys(
	CATEGORIES,
) as Connector["category"][];

export type Tab =
	| "overview"
	| "schema"
	| "sample"
	| "indexes"
	| "datasets"
	| "llms"
	| "tools"
	| "usage"
	| "settings"
	| "advanced";

const TABS: {
	key: Tab;
	label: string;
	needs?: Connector["capabilities"][number];
}[] = [
	{ key: "overview", label: "Overview" },
	{ key: "schema", label: "Schema", needs: "schema" },
	{ key: "sample", label: "Sample", needs: "sample" },
	{ key: "indexes", label: "Indexes", needs: "indexes" },
	{ key: "datasets", label: "Datasets", needs: "datasets" },
	{ key: "llms", label: "LLMs", needs: "llms" },
	{ key: "tools", label: "Tools" },
	{ key: "usage", label: "Usage" },
	{ key: "settings", label: "Settings" },
	{ key: "advanced", label: "Advanced" },
];

/**
 * What a dataset source calls its datasets: "Files" for a store of files, "Tables" for a SQL database, "Extracts"
 * for web pages, else "Datasets".
 */
export function datasetsLabel(connector: Connector | undefined): string {
	if (connector?.protocol === "s3") return "Files";
	if (connector?.category === "sql-database") return "Tables";
	return connector?.category === "web" ? "Extracts" : "Datasets";
}

/** The tabs a connection's page shows: its category's from its capabilities, then Tools, Usage, Settings and Advanced. */
export function tabsFor(
	connector: Connector | undefined,
): { key: Tab; label: string }[] {
	const capabilities = connector?.capabilities ?? [];
	return TABS.filter((t) => !t.needs || capabilities.includes(t.needs)).map(
		({ key, label }) => ({
			key,
			label: key === "datasets" ? datasetsLabel(connector) : label,
		}),
	);
}

const count = new Intl.NumberFormat();

/**
 * The first two figures a connection holds, as one line: "3 nodes · 2 relationships".
 * `exact` keeps every digit; otherwise a large figure is short ("54.1K").
 */
export function holds(stats: Stats | null | undefined, exact = false): string {
	if (!stats) return "—";
	return stats.figures
		.slice(0, 2)
		.map(
			(f) =>
				`${typeof f.value === "number" ? (exact ? count.format(f.value) : short(f.value)) : (f.value ?? "—")} ${f.label.toLowerCase()}`,
		)
		.join(" · ");
}

/** "18 Nov 2026", from an ISO date. */
export function day(iso: string): string {
	return new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, {
		day: "numeric",
		month: "short",
		year: "numeric",
		timeZone: "UTC",
	});
}
