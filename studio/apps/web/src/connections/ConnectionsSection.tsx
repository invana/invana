/**
 * Settings › Connections: every saved connection, grouped by category. Admins
 * see tiles for the last 30 days (connections, calls, refused, failed) and, on
 * each row, calls with a sparkline, failed, p95, who used it most and
 * when it was last used; everyone sees its state, its connector and what it
 * holds. Every number comes from the engine. A connection's name opens it.
 */

import { Sparkline } from "@invana/charts";
import {
	Avatar,
	AvatarFallback,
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
	Tooltip,
	TooltipContent,
	TooltipProvider,
	TooltipTrigger,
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
import { agoShort, checkLabel, checkTone, ms, short, shortMs } from "./status";

const count = new Intl.NumberFormat();

/** A cell never wraps, so every row keeps one height. */
const ONE_LINE = "whitespace-nowrap";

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
	const columns = admin ? 8 : 4;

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

			<TooltipProvider>
				<div className="border border-border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead className={ONE_LINE}>Connection</TableHead>
								<TableHead className={ONE_LINE}>Kind</TableHead>
								<TableHead className={ONE_LINE}>Holds</TableHead>
								{admin ? (
									<>
										<TableHead className={`${ONE_LINE} text-right`}>
											Calls
										</TableHead>
										<TableHead className={`${ONE_LINE} text-right`}>
											Failed
										</TableHead>
										<TableHead className={`${ONE_LINE} text-right`}>
											p95
										</TableHead>
										<TableHead className={`${ONE_LINE} text-center`}>
											Most used by
										</TableHead>
										<TableHead className={ONE_LINE}>Last used</TableHead>
									</>
								) : (
									<TableHead className={ONE_LINE}>Last check</TableHead>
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
			</TooltipProvider>
		</div>
	);
}

/** A short figure; hovering it shows every digit. A screen reader hears the exact one. */
function Figure({ text, exact }: { text: string; exact: string }) {
	if (text === exact) return <>{text}</>;
	return (
		<Tooltip>
			<TooltipTrigger asChild>
				<span className="cursor-default">
					<span aria-hidden>{text}</span>
					<span className="sr-only">{exact}</span>
				</span>
			</TooltipTrigger>
			<TooltipContent>{exact}</TooltipContent>
		</Tooltip>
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
			<TableCell className={ONE_LINE}>
				<span className="flex items-center gap-2">
					<StatusDot tone={checkTone(last)} label={checkLabel(last)} />
					<button
						type="button"
						title={connection.name}
						className="max-w-36 truncate text-left font-semibold hover:underline"
						onClick={onOpen}
					>
						{connection.name}
					</button>
				</span>
			</TableCell>
			<TableCell className={ONE_LINE}>
				<span className="flex items-center gap-2">
					<BrandMark name={kind} src={icon} size="sm" />
					{kind}
				</span>
			</TableCell>
			<TableCell className={`${ONE_LINE} text-muted-foreground`}>
				<Figure
					text={holds(connection.stats)}
					exact={holds(connection.stats, true)}
				/>
			</TableCell>
			{usage === undefined ? (
				<TableCell className={`${ONE_LINE} text-muted-foreground`}>
					{last ? agoShort(last.checked_at) : "Not checked yet"}
				</TableCell>
			) : (
				<>
					<TableCell className={ONE_LINE}>
						<span className="flex items-center justify-end gap-2.5 tabular-nums">
							<span className="flex h-[22px] w-12 shrink-0 items-center">
								{usage && (
									<Sparkline
										values={usage.per_day.map((d) => d.calls)}
										width={48}
										height={22}
										label={`${connection.name}, calls a day`}
									/>
								)}
							</span>
							<span className="min-w-12 shrink-0 text-right">
								<Figure
									text={short(usage?.calls ?? 0)}
									exact={count.format(usage?.calls ?? 0)}
								/>
							</span>
						</span>
					</TableCell>
					<TableCell className={`${ONE_LINE} text-right tabular-nums`}>
						<Figure
							text={short(usage?.failed ?? 0)}
							exact={count.format(usage?.failed ?? 0)}
						/>
					</TableCell>
					<TableCell
						className={`${ONE_LINE} text-right text-muted-foreground tabular-nums`}
					>
						{usage?.p95_ms != null ? (
							<Figure text={shortMs(usage.p95_ms)} exact={ms(usage.p95_ms)} />
						) : (
							"—"
						)}
					</TableCell>
					<TableCell className={`${ONE_LINE} text-center`}>
						{usage?.top_person ? (
							<Tooltip>
								<TooltipTrigger asChild>
									<Avatar size="xs" className="inline-flex">
										<AvatarFallback className="font-semibold">
											{usage.top_person.trim().charAt(0).toUpperCase() || "?"}
										</AvatarFallback>
									</Avatar>
								</TooltipTrigger>
								<TooltipContent>{usage.top_person}</TooltipContent>
							</Tooltip>
						) : (
							<span className="text-muted-foreground">—</span>
						)}
					</TableCell>
					<TableCell className={`${ONE_LINE} text-muted-foreground`}>
						{usage?.last_used_at ? agoShort(usage.last_used_at) : "Never"}
					</TableCell>
				</>
			)}
		</TableRow>
	);
}
