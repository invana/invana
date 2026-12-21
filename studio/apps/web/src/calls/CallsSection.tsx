/**
 * Settings › Tool calls: the person's own calls to connections' tools, newest
 * first, a page of 12 at a time from the engine, with every filter applied
 * there too. A row opens in the right sheet. The first page pins the paging to
 * the newest call (`until`), so calls that arrive meanwhile do not shift later
 * pages. Every figure is the engine's; Studio only formats.
 *
 * `?settings=calls/<connection id>` opens it filtered to that connection.
 */

import {
	type ColumnDef,
	type RemotePageQuery,
	RemotePaginatedTable,
	type TableFilter,
} from "@invana/tables";
import { Badge, SectionHeader } from "@invana/ui";
import { type components, problemMessage } from "@invana-studio/api-client";
import { useMemo, useRef, useState } from "react";
import { api } from "@/app/session";
import { useConnections, useConnectors } from "@/connections/queries";
import { shortMs } from "@/connections/status";
import { useSettingsRoute } from "@/settings/route";
import { CallSheet } from "./CallSheet";

type Call = components["schemas"]["ToolCallOut"];
type Outcome = components["schemas"]["ToolCallOut"]["outcome"];

const time = new Intl.DateTimeFormat(undefined, {
	dateStyle: "medium",
	timeStyle: "medium",
});

const DAY = 24 * 3600 * 1000;
const WHEN = [
	{ value: "7", label: "Last 7 days" },
	{ value: "30", label: "Last 30 days" },
	{ value: "90", label: "Last 90 days" },
];
const SLOWER = [
	{ value: "100", label: "100 ms" },
	{ value: "1000", label: "1 s" },
	{ value: "5000", label: "5 s" },
	{ value: "30000", label: "30 s" },
];
const OUTCOMES: { value: Outcome; label: string }[] = [
	{ value: "ok", label: "OK" },
	{ value: "failed", label: "Failed" },
	{ value: "refused", label: "Refused" },
];

const TONE = {
	ok: "success",
	failed: "destructive",
	refused: "warning",
} as const;

const muted = (value: string | null | undefined) => (
	<span className="text-muted-foreground">{value ?? "—"}</span>
);

const COLUMNS: ColumnDef<Call>[] = [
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
		id: "connection",
		header: "Connection",
		cell: ({ row }) => (
			<span>
				{row.original.connection.name ?? "—"}{" "}
				{muted(row.original.connection.kind)}
			</span>
		),
	},
	{ id: "tool", header: "Tool", cell: ({ row }) => row.original.tool ?? "—" },
	{
		id: "through",
		header: "Through",
		cell: ({ row }) =>
			muted(row.original.through === "assistant" ? "the assistant" : null),
	},
	{
		id: "duration",
		header: "Duration",
		cell: ({ row }) =>
			muted(
				row.original.duration_ms === null
					? null
					: shortMs(row.original.duration_ms),
			),
	},
	{
		id: "outcome",
		header: "Outcome",
		cell: ({ row }) => (
			<Badge variant="soft" tone={TONE[row.original.outcome]}>
				{row.original.outcome}
			</Badge>
		),
	},
	{
		id: "came_back",
		header: "What came back",
		cell: ({ row }) => (
			<span
				className="block max-w-64 truncate text-muted-foreground"
				title={row.original.error ?? undefined}
			>
				{row.original.error ?? "—"}
			</span>
		),
	},
];

/** `header`: off when Settings › Activity draws the one header above its switch. */
export function CallsSection({ header = true }: { header?: boolean }) {
	const settings = useSettingsRoute();
	const connections = useConnections();
	const connectors = useConnectors();
	const until = useRef<string | null>(null);
	const listed = useRef<Call[]>([]);
	const [open, setOpen] = useState<string | null>(null);
	const [shown, setShown] = useState<Call[]>([]);
	const first = settings.path[0];

	const filters = useMemo<TableFilter<Call>[]>(
		() => [
			{ id: "when", label: "When", single: true, options: WHEN },
			{
				id: "kind",
				label: "Kind",
				single: true,
				options: (connectors.data ?? []).map((c) => ({
					value: c.kind,
					label: c.title,
				})),
			},
			{
				id: "connection",
				label: "Connection",
				options: (connections.data ?? []).map((c) => ({
					value: c.id,
					label: c.name,
				})),
			},
			{ id: "outcome", label: "Outcome", options: OUTCOMES },
			{ id: "slower", label: "Duration ≥", single: true, options: SLOWER },
		],
		[connections.data, connectors.data],
	);

	const fetchPage = async ({
		pageIndex,
		pageSize,
		filters: picked,
		search,
		signal,
	}: RemotePageQuery) => {
		const days = Number(picked.when?.[0] ?? 30);
		const { data, error } = await api.GET("/api/access/tool-calls", {
			params: {
				query: {
					from: new Date(Date.now() - days * DAY).toISOString(),
					kind: picked.kind?.[0],
					connection_id: picked.connection,
					outcome: picked.outcome as Outcome[] | undefined,
					min_ms: picked.slower ? Number(picked.slower[0]) : undefined,
					q: search || undefined,
					until: pageIndex === 0 ? undefined : (until.current ?? undefined),
					offset: pageIndex * pageSize,
					limit: pageSize,
				},
			},
			signal,
		});
		if (error || !data) throw new Error(problemMessage(error));
		if (pageIndex === 0) until.current = data.until;
		listed.current = data.calls;
		setShown(data.calls);
		return { rows: data.calls, total: data.total };
	};

	return (
		<div className="space-y-4">
			{header && <SectionHeader title="Tool calls" />}
			<p className="text-muted-foreground">
				The calls you made to your connections' tools, and those the assistant
				made for you, newest first.
			</p>
			<RemotePaginatedTable<Call>
				key={first ?? "all"}
				columns={COLUMNS}
				fetchPage={fetchPage}
				getRowId={(call) => call.id}
				filters={filters}
				defaultFilterValues={first ? { connection: [first] } : undefined}
				noun="calls match"
				searchPlaceholder="Search by tool"
				enableSorting={false}
				pageSize={12}
				pageSizeOptions={false}
				emptyState="No calls match."
				onRowClick={(call) => setOpen(call.id)}
			/>
			<CallSheet
				ids={shown.map((c) => c.id)}
				selected={open}
				onSelect={setOpen}
				onClose={() => setOpen(null)}
			/>
		</div>
	);
}
