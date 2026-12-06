/**
 * Settings › Activity: the person's own events, newest first, a page at a time
 * from the engine: sign-ins, key and connection changes, and what they accepted.
 * It is the access record filtered to them, never the install's, and it holds no
 * tool calls: those are in Tool calls.
 *
 * The first page pins the paging to the newest event (`until`); later pages
 * send it back, so events that arrive meanwhile do not shift them. Going back
 * to the first page — a new filter or page size — reads afresh.
 */

import {
	type ColumnDef,
	type RemotePageQuery,
	RemotePaginatedTable,
	type TableFilter,
} from "@invana/tables";
import { Badge, SectionHeader } from "@invana/ui";
import { type components, problemMessage } from "@invana-studio/api-client";
import { useRef } from "react";
import { api } from "@/app/session";

type Event = components["schemas"]["AccessEventOut"];
type Action = components["schemas"]["AccessAction"];
type Outcome = components["schemas"]["Outcome"];

/** What an event reads as; `tool_called` is left out, since Tool calls lists those. */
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
	world_changed: "World changed",
	guardrail_changed: "Guardrail changed",
	llm_defaults_changed: "Default LLMs changed",
	storage_changed: "Storage changed",
	proposal_accepted: "Proposal step accepted",
	proposal_rejected: "Proposal step rejected",
	tool_called: "Tool called",
	model_created: "Model created",
	model_deleted: "Model deleted",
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

const FILTERS: TableFilter<Event>[] = [
	{
		id: "action",
		label: "Action",
		options: Object.entries(ACTIONS).map(([value, label]) => ({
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

const COLUMNS: ColumnDef<Event>[] = [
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
		cell: ({ row }) => ACTIONS[row.original.action],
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

export function ActivitySection() {
	const until = useRef<string | null>(null);

	const fetchPage = async ({
		pageIndex,
		pageSize,
		filters,
		signal,
	}: RemotePageQuery) => {
		const { data, error } = await api.GET("/api/access/activity", {
			params: {
				query: {
					action: filters.action as Action[] | undefined,
					outcome: filters.outcome?.[0] as Outcome | undefined,
					until: pageIndex === 0 ? undefined : (until.current ?? undefined),
					offset: pageIndex * pageSize,
					limit: pageSize,
				},
			},
			signal,
		});
		if (error || !data) throw new Error(problemMessage(error));
		if (pageIndex === 0) until.current = data.until;
		return { rows: data.events, total: data.total };
	};

	return (
		<div className="space-y-4">
			<SectionHeader title="Activity" />
			<p className="text-muted-foreground">
				Your sign-ins, key and connection changes, and what you accepted, newest
				first. The calls you made are in Tool calls.
			</p>
			<RemotePaginatedTable<Event>
				columns={COLUMNS}
				fetchPage={fetchPage}
				getRowId={(event) => event.id}
				filters={FILTERS}
				noun="events"
				searchable={false}
				enableSorting={false}
				pageSize={50}
				pageSizeOptions={[25, 50, 100, 200]}
				allowCustomPageSize={false}
				emptyState="Nothing recorded yet."
			/>
		</div>
	);
}
