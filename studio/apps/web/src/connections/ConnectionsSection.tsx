/**
 * Settings › Connections: every saved connection, grouped by category. Admins
 * see tiles for the last 30 days (connections, calls, refused, failed) and, on
 * each row, calls with a sparkline, refused, failed, p95, who used it most and
 * when it was last used; everyone sees its state, its connector and what it
 * holds. Every number comes from the engine. A connection's name opens it.
 */

import { Sparkline } from "@invana/charts";
import {
	BrandMark,
	Button,
	EmptyState,
	MetricGrid,
	MetricTile,
	SearchInput,
	SectionHeader,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import { Fragment, useState } from "react";
import { askA, ErrorAlert, Loading } from "@/app/states";
import { CATEGORIES, CATEGORY_ORDER, holds } from "./categories";
import {
	type Connection,
	type ConnectionUsage,
	useConnections,
	useConnectionsUsage,
	useConnectors,
} from "./queries";
import { ago, checkLabel, checkTone, ms } from "./status";

const count = new Intl.NumberFormat();

export function ConnectionsSection({ go }: { go: (path: string) => void }) {
	const { isAdmin: admin } = useRole();
	const connections = useConnections();
	const connectors = useConnectors();
	const usage = useConnectionsUsage(admin);
	const [filter, setFilter] = useState("");

	const connector = (kind: string) =>
		connectors.data?.find((c) => c.kind === kind);
	const title = (kind: string) => connector(kind)?.title ?? kind;
	const used = (id: string) =>
		usage.data?.connections.find((u) => u.connection_id === id);
	const add = admin && (
		<Button size="sm" onClick={() => go("connections/new")}>
			Add a connection
		</Button>
	);

	if (connections.isError) {
		return (
			<ErrorAlert
				error={connections.error}
				onRetry={() => void connections.refetch()}
			/>
		);
	}
	if (connections.isPending) return <Loading />;
	if (connections.data.length === 0) {
		return (
			<EmptyState
				title="No connections yet"
				description={
					admin
						? "Add a graph database or a tool to start."
						: askA("admin", "add one")
				}
				actions={add}
			/>
		);
	}

	const needle = filter.trim().toLowerCase();
	const shown = connections.data.filter((c) =>
		[c.name, title(c.kind), c.address ?? ""].some((text) =>
			text.toLowerCase().includes(needle),
		),
	);
	const groups = CATEGORY_ORDER.map((category) => ({
		category,
		rows: shown.filter((c) => connector(c.kind)?.category === category),
	})).filter((g) => g.rows.length > 0);
	const columns = admin ? 9 : 4;

	return (
		<div className="flex flex-col gap-4">
			<SectionHeader
				bare
				className="px-0"
				title="Connections"
				count={connections.data.length}
				actions={add}
			/>
			<p className="text-muted-foreground">
				Every source and tool Invana reaches
				{admin && ", and how each was used in the last 30 days"}
			</p>

			{admin && (
				<MetricGrid columns={4}>
					<MetricTile label="Connections" value={connections.data.length} />
					<MetricTile
						label="Calls"
						value={usage.data ? count.format(usage.data.calls) : "—"}
						caption="last 30 days"
					/>
					<MetricTile
						label="Refused"
						value={usage.data ? count.format(usage.data.refused) : "—"}
						caption="by a role switch or a World"
						tone={usage.data?.refused ? "warning" : undefined}
						flagged={Boolean(usage.data?.refused)}
					/>
					<MetricTile
						label="Failed"
						value={usage.data ? count.format(usage.data.failed) : "—"}
						caption="the source answered with an error"
					/>
				</MetricGrid>
			)}

			<div className="w-72">
				<SearchInput
					aria-label="Find a connection"
					placeholder="Find a connection"
					value={filter}
					onChange={setFilter}
				/>
			</div>

			<div className="border border-border">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Connection</TableHead>
							<TableHead>Kind</TableHead>
							<TableHead>Holds</TableHead>
							{admin ? (
								<>
									<TableHead>Calls</TableHead>
									<TableHead className="text-right">Refused</TableHead>
									<TableHead className="text-right">Failed</TableHead>
									<TableHead className="text-right">p95</TableHead>
									<TableHead>Most used by</TableHead>
									<TableHead>Last used</TableHead>
								</>
							) : (
								<TableHead>Last check</TableHead>
							)}
						</TableRow>
					</TableHeader>
					<TableBody>
						{groups.map(({ category, rows }) => (
							<Fragment key={category}>
								<TableRow className="bg-secondary hover:bg-secondary">
									<TableCell colSpan={columns}>
										<span className="font-semibold text-xs uppercase tracking-wider">
											{CATEGORIES[category]}
										</span>
									</TableCell>
								</TableRow>
								{rows.map((c) => (
									<Row
										key={c.id}
										connection={c}
										kind={title(c.kind)}
										icon={connector(c.kind)?.icon}
										usage={admin ? (used(c.id) ?? null) : undefined}
										onOpen={() => go(`connections/${c.id}`)}
									/>
								))}
							</Fragment>
						))}
						{shown.length === 0 && (
							<TableRow>
								<TableCell
									colSpan={columns}
									className="text-center text-muted-foreground"
								>
									No connection matches “{filter}”.
								</TableCell>
							</TableRow>
						)}
					</TableBody>
				</Table>
			</div>
		</div>
	);
}

/** One connection; `usage` is null for an unused one, and left out for someone who may not see use. */
function Row({
	connection,
	kind,
	icon,
	usage,
	onOpen,
}: {
	connection: Connection;
	kind: string;
	icon?: string | null;
	usage?: ConnectionUsage | null;
	onOpen: () => void;
}) {
	const last = connection.last_check;
	return (
		<TableRow>
			<TableCell>
				<span className="flex items-center gap-2">
					<StatusDot tone={checkTone(last)} label={checkLabel(last)} />
					<button
						type="button"
						className="font-semibold hover:underline"
						onClick={onOpen}
					>
						{connection.name}
					</button>
				</span>
			</TableCell>
			<TableCell>
				<span className="flex items-center gap-2">
					<BrandMark name={kind} src={icon} size="sm" />
					{kind}
				</span>
			</TableCell>
			<TableCell className="text-muted-foreground">
				{holds(connection.stats)}
			</TableCell>
			{usage === undefined ? (
				<TableCell className="text-muted-foreground">
					{last ? ago(last.checked_at) : "Not checked yet"}
				</TableCell>
			) : (
				<>
					<TableCell>
						<span className="flex items-center gap-2.5 tabular-nums">
							{usage && (
								<Sparkline
									values={usage.per_day.map((d) => d.calls)}
									width={96}
									height={22}
									label={`${connection.name}, calls a day`}
								/>
							)}
							{count.format(usage?.calls ?? 0)}
						</span>
					</TableCell>
					<TableCell
						className={
							usage?.refused
								? "text-right text-warning tabular-nums"
								: "text-right text-muted-foreground tabular-nums"
						}
					>
						{count.format(usage?.refused ?? 0)}
					</TableCell>
					<TableCell className="text-right tabular-nums">
						{count.format(usage?.failed ?? 0)}
					</TableCell>
					<TableCell className="text-right text-muted-foreground tabular-nums">
						{usage?.p95_ms != null ? ms(usage.p95_ms) : "—"}
					</TableCell>
					<TableCell>{usage?.top_person ?? "—"}</TableCell>
					<TableCell className="text-muted-foreground">
						{usage?.last_used_at ? ago(usage.last_used_at) : "Never"}
					</TableCell>
				</>
			)}
		</TableRow>
	);
}
