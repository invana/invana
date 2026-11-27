/**
 * Admin › Access record: the install's events, newest first, a page at a time from the engine: when, who, action,
 * outcome, via, address and request id. Action and Outcome are filters; the search box finds a person by username.
 *
 * The first page pins the paging to the newest event (`until`); later pages send it back, so events that arrive
 * meanwhile do not shift them. It holds who did what, and none of what a person owns.
 */
import {
	type ColumnDef,
	type RemotePageQuery,
	RemotePaginatedTable,
	type TableFilter,
} from "@invana/tables";
import { Badge } from "@invana/ui";
import { type components, problemMessage } from "@invana-studio/api-client";
import { useRef } from "react";
import { ACTIONS, muted, time } from "@/activity/ActivitySection";
import { api } from "@/app/session";

type Event = components["schemas"]["AccessEventOut"];
type Action = components["schemas"]["AccessAction"];
type Outcome = components["schemas"]["Outcome"];

const WORDS: Partial<Record<Action, string>> = {
	...ACTIONS,
	user_changed: "User changed",
	tool_called: "Tool called",
};

const FILTERS: TableFilter<Event>[] = [
	{
		id: "action",
		label: "Action",
		options: Object.entries(WORDS).map(([value, label]) => ({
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
	{ id: "who", header: "Who", cell: ({ row }) => muted(row.original.username) },
	{
		id: "action",
		header: "Action",
		cell: ({ row }) => WORDS[row.original.action] ?? row.original.action,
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

export function AccessTab() {
	const until = useRef<string | null>(null);

	const fetchPage = async ({
		pageIndex,
		pageSize,
		filters,
		search,
		signal,
	}: RemotePageQuery) => {
		const { data, error } = await api.GET("/api/access/events", {
			params: {
				query: {
					action: filters.action as Action[] | undefined,
					outcome: filters.outcome?.[0] as Outcome | undefined,
					username: search || undefined,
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
		<RemotePaginatedTable<Event>
			columns={COLUMNS}
			fetchPage={fetchPage}
			getRowId={(event) => event.id}
			filters={FILTERS}
			noun="events"
			searchPlaceholder="Find a person by username"
			enableSorting={false}
			pageSize={50}
			pageSizeOptions={[25, 50, 100, 200]}
			allowCustomPageSize={false}
			emptyState="Nothing recorded yet."
		/>
	);
}
