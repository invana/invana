/**
 * The events table of Settings › Audit, exported as `web/audit` so an app that composes Studio reuses it
 * rather than copying it: when, action, outcome, via, address and request id, newest first, a page at a time
 * from the engine, with Action and Outcome filters.
 *
 * | Prop | Is |
 * |---|---|
 * | `load` | reads one page of events for a query; the table owns paging, filters and `until` |
 * | `users` | adds a User column and a search box that finds a person by username; off by default |
 * | `labels` | rewords actions for this view, such as `{ user_changed: "User changed" }` where it lists everyone's; the rest read as `ACTIONS` |
 *
 * ```tsx
 * <AuditTable load={(query, signal) => readEvents(query, signal)} users />
 * ```
 *
 * The first page pins the paging to the newest event (`until`); later pages send it back, so events that arrive
 * meanwhile do not shift them. Going back to the first page — a new filter, search or page size — reads afresh.
 */

import {
	type ColumnDef,
	type RemotePageQuery,
	RemotePaginatedTable,
	type TableFilter,
} from "@invana/tables";
import { Badge } from "@invana/ui";
import type { components } from "@invana-studio/api-client";
import { useMemo, useRef } from "react";

export type AuditEvent = components["schemas"]["AccessEventOut"];
type Action = components["schemas"]["AccessAction"];
type Outcome = components["schemas"]["Outcome"];

/** What the table asks `load` for: the filters set, and the page. */
export type AuditQuery = {
	action?: Action[];
	outcome?: Outcome;
	username?: string; // only when `users` is on and the search box holds a name
	until?: string; // the newest event of the first page, sent back for later pages
	offset: number;
	limit: number;
};

/** One page back from `load`, as the engine answers it. */
export type AuditPage = components["schemas"]["AccessEventsOut"];

/** What an event reads as, tool calls included. */
export const ACTIONS: Record<Action, string> = {
	sign_in: "Signed in",
	sign_in_failed: "Sign-in failed",
	sign_out: "Signed out",
	refresh_reused: "Session token reused",
	api_key_created: "API key created",
	api_key_revoked: "API key revoked",
	api_key_changed: "API key agent changed",
	user_changed: "Profile changed",
	password_changed: "Password changed",
	access_denied: "Access denied",
	policy_changed: "Policy changed",
	connection_created: "Connection added",
	connection_updated: "Connection changed",
	connection_deleted: "Connection deleted",
	model_repaired: "Model repaired",
	index_dropped: "Index dropped",
	world_changed: "World changed",
	llm_defaults_changed: "Default LLMs changed",
	storage_changed: "Storage changed",
	proposal_accepted: "Proposal step accepted",
	proposal_rejected: "Proposal step rejected",
	tool_called: "Tool called",
	model_created: "Model created",
	model_deleted: "Model deleted",
	model_hue_changed: "Model colour changed",
	type_icon_changed: "Type icon changed",
	draft_started: "Draft started",
	draft_discarded: "Draft discarded",
	model_published: "Model published",
	stitch_declared: "Stitch declared",
	stitch_changed: "Stitch changed",
	stitch_removed: "Stitch removed",
	load_settled: "Load written",
	load_undone: "Load undone",
	graph_deleted: "Graph deleted",
	board_read: "Board read",
};

export const time = new Intl.DateTimeFormat(undefined, {
	dateStyle: "medium",
	timeStyle: "medium",
});

/** The Action and Outcome filters, actions worded as `names`. */
const filtersFor = (
	names: Record<Action, string>,
): TableFilter<AuditEvent>[] => [
	{
		id: "action",
		label: "Action",
		options: Object.entries(names).map(([value, label]) => ({
			value,
			label: label as string,
		})),
	},
	{
		id: "outcome",
		label: "Outcome",
		single: true,
		options: [
			{ value: "allowed", label: "Allowed" },
			{ value: "denied", label: "Denied" },
		],
	},
];

export const muted = (value: string | null) => (
	<span className="text-muted-foreground">{value ?? "—"}</span>
);

/** The columns, actions worded as `names`. */
const columnsFor = (names: Record<Action, string>): ColumnDef<AuditEvent>[] => [
	{
		id: "when",
		header: "When",
		cell: ({ row }) => (
			<span className="whitespace-nowrap">
				{time.format(new Date(row.original.occurred_at))}
			</span>
		),
	},
	{
		id: "action",
		header: "Action",
		cell: ({ row }) => names[row.original.action],
	},
	{
		id: "outcome",
		header: "Outcome",
		cell: ({ row }) => (
			<Badge
				variant="soft"
				tone={row.original.outcome === "allowed" ? "success" : "destructive"}
			>
				{row.original.outcome}
			</Badge>
		),
	},
	{ id: "via", header: "Via", cell: ({ row }) => muted(row.original.via) },
	{
		id: "address",
		header: "Address",
		cell: ({ row }) => muted(row.original.ip),
	},
	{
		id: "request",
		header: "Request",
		cell: ({ row }) => (
			<span
				className="font-mono text-muted-foreground"
				title={row.original.request_id}
			>
				{row.original.request_id.slice(-8)}
			</span>
		),
	},
];

const USER: ColumnDef<AuditEvent> = {
	id: "user",
	header: "User",
	cell: ({ row }) => muted(row.original.username),
};

/** The events `load` reads, a page at a time, with the User column and search when `users` is on. */
export function AuditTable({
	load,
	users = false,
	labels,
}: {
	load: (query: AuditQuery, signal: AbortSignal) => Promise<AuditPage>;
	users?: boolean;
	labels?: Partial<Record<Action, string>>;
}) {
	const until = useRef<string | null>(null);
	const [columns, filters] = useMemo((): [
		ColumnDef<AuditEvent>[],
		TableFilter<AuditEvent>[],
	] => {
		const names = { ...ACTIONS, ...labels };
		const shown = columnsFor(names);
		return [
			users ? [shown[0], USER, ...shown.slice(1)] : shown,
			filtersFor(names),
		];
	}, [users, labels]);

	const fetchPage = async ({
		pageIndex,
		pageSize,
		filters,
		search,
		signal,
	}: RemotePageQuery) => {
		const data = await load(
			{
				action: filters.action as Action[] | undefined,
				outcome: filters.outcome?.[0] as Outcome | undefined,
				username: (users && search) || undefined,
				until: pageIndex === 0 ? undefined : (until.current ?? undefined),
				offset: pageIndex * pageSize,
				limit: pageSize,
			},
			signal,
		);
		if (pageIndex === 0) until.current = data.until;
		return { rows: data.events, total: data.total };
	};

	return (
		<RemotePaginatedTable<AuditEvent>
			columns={columns}
			fetchPage={fetchPage}
			getRowId={(event) => event.id}
			filters={filters}
			noun="events"
			searchable={users}
			searchPlaceholder="Find a person by username"
			enableSorting={false}
			pageSize={50}
			pageSizeOptions={[25, 50, 100, 200]}
			allowCustomPageSize={false}
			emptyState="Nothing recorded yet."
		/>
	);
}
