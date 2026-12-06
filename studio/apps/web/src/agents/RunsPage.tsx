/**
 * Agents › Runs (AGP-6): every run of every agent the person has; a conversation with the assistant is
 * the assistant's runs, one per question. Filters (agent, status, from, when) and the page live in the address,
 * and the engine filters, counts and pages. A row opens its run; a run waiting for the person's approval reads
 * **waiting for you** and opens on its approval card.
 *
 * `RunsView` is the table with its filters; an agent's Runs tab shows it fixed to that agent.
 */

import {
	Button,
	EmptyState,
	MultiFilterChip,
	RunStatusText,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Bot } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import { accessPaths } from "@/access/paths";
import { count } from "@/app/PageTitle";
import { PageHeader } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { agentPaths } from "./paths";
import {
	RUNS_PAGE,
	type Run,
	type RunFilters,
	useAgents,
	useRuns,
} from "./queries";

const STATUSES = [
	{ value: "running", label: "Running" },
	{ value: "waiting", label: "Waiting for you" },
	{ value: "answered", label: "Finished" },
	{ value: "stopped", label: "Stopped" },
	{ value: "failed", label: "Failed" },
	{ value: "refused", label: "Refused" },
];
const SOURCES = [
	{ value: "run_it", label: "Run it" },
	{ value: "conversation", label: "Conversation" },
];
const WHEN = [{ value: "today", label: "Today" }];

/** A run's state as the kit's run status, and its word. */
export function RunState({ run }: { run: Pick<Run, "state" | "refused"> }) {
	if (run.state === "waiting")
		return <RunStatusText status="awaiting_approval" label="waiting for you" />;
	if (run.refused > 0)
		return (
			<RunStatusText
				status="failed"
				label={`refused at ${count(run.refused, "step")}`}
			/>
		);
	switch (run.state) {
		case "running":
			return <RunStatusText status="running" label="running" />;
		case "answered":
			return <RunStatusText status="succeeded" label="finished" />;
		case "stopped":
			return <RunStatusText status="cancelled" label="stopped" />;
		default:
			return <RunStatusText status="failed" label={run.state ?? "failed"} />;
	}
}

/** Where a run came from: Run it, or the conversation it is one question of. */
export function runFrom(run: Pick<Run, "source" | "title">): string {
	return run.source === "run_it" ? "Run it" : `Conversation · “${run.title}”`;
}

/** When a run started: the time today, else the date and time. */
export function started(iso: string): string {
	const at = new Date(iso);
	const today = new Date().toDateString() === at.toDateString();
	return today
		? at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
		: at.toLocaleString([], {
				day: "numeric",
				month: "short",
				hour: "2-digit",
				minute: "2-digit",
			});
}

export function RunsPage() {
	return (
		<div className="flex h-full flex-col bg-card">
			<PageHeader
				icon={null}
				title="Runs"
				lead="every agent's runs; a conversation with the assistant is the assistant's runs, one per question"
				actions={
					<Button asChild size="sm" variant="ghost">
						<Link to={accessPaths.activity()}>Activity in Access</Link>
					</Button>
				}
			/>
			<div className="min-h-0 flex-1 overflow-auto">
				<div className="flex flex-col gap-4 px-6 pt-4 pb-24">
					<RunsView />
				</div>
			</div>
		</div>
	);
}

export function RunsView({ agent }: { agent?: string }) {
	const [params, setParams] = useSearchParams();
	const filters: RunFilters = {
		agent: agent ?? params.get("agent") ?? "",
		status: (params.get("status") ?? "") as RunFilters["status"],
		source: (params.get("source") ?? "") as RunFilters["source"],
		today: params.get("when") === "today",
		page: Number(params.get("page") ?? 0) || 0,
	};
	const agents = useAgents();
	const runs = useRuns(filters);

	/** Change one filter; any change but the page goes back to the first page. */
	const set = (
		key: "agent" | "status" | "source" | "when" | "page",
		value: string,
	) =>
		setParams(
			(now) => {
				const next = new URLSearchParams(now);
				if (value) next.set(key, value);
				else next.delete(key);
				if (key !== "page") next.delete("page");
				return next;
			},
			{ replace: true },
		);

	const one = (value: string) => (value ? [value] : []);

	return (
		<div className="flex flex-col gap-4">
			<div className="flex flex-wrap items-center gap-2">
				{!agent && (
					<MultiFilterChip
						label="Agent:"
						allLabel="all"
						multiple={false}
						options={(agents.data ?? []).map((a) => ({
							value: a.id,
							label: a.name,
						}))}
						value={one(filters.agent)}
						onChange={(v) => set("agent", v[0] ?? "")}
					/>
				)}
				<MultiFilterChip
					label="Status:"
					allLabel="all"
					multiple={false}
					options={STATUSES}
					value={one(filters.status)}
					onChange={(v) => set("status", v[0] ?? "")}
				/>
				<MultiFilterChip
					label="From:"
					allLabel="all"
					multiple={false}
					options={SOURCES}
					value={one(filters.source)}
					onChange={(v) => set("source", v[0] ?? "")}
				/>
				<MultiFilterChip
					label="When:"
					allLabel="all"
					multiple={false}
					options={WHEN}
					value={filters.today ? ["today"] : []}
					onChange={(v) => set("when", v[0] ?? "")}
				/>
				<span className="flex-1" />
				{runs.data && (
					<span className="text-muted-foreground text-sm">
						{count(runs.data.totals.runs, "run")} ·{" "}
						{runs.data.totals.refused.toLocaleString()} refused ·{" "}
						{runs.data.totals.running.toLocaleString()} running ·{" "}
						{runs.data.totals.waiting.toLocaleString()} waiting
					</span>
				)}
			</div>
			{runs.isPending ? (
				<Loading />
			) : runs.isError ? (
				<ErrorAlert error={runs.error} onRetry={() => runs.refetch()} />
			) : runs.data.runs.length === 0 ? (
				<EmptyState
					title="No runs"
					description="A run is one piece of work by one agent: Run it, or a question to the assistant."
				/>
			) : (
				<>
					<div className="border">
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Started</TableHead>
									{!agent && <TableHead>Agent</TableHead>}
									<TableHead>From</TableHead>
									<TableHead>Sent to</TableHead>
									<TableHead>Status</TableHead>
									<TableHead className="text-right">Steps</TableHead>
									<TableHead className="text-right">Tokens</TableHead>
								</TableRow>
							</TableHeader>
							<TableBody>
								{runs.data.runs.map((r) => (
									<TableRow key={r.id}>
										<TableCell>
											<Link
												to={agentPaths.run(r.id)}
												className="hover:underline"
											>
												{started(r.created_at)}
											</Link>
										</TableCell>
										{!agent && (
											<TableCell>
												<span className="inline-flex items-center gap-1.5 font-mono">
													<Bot
														className="size-3 text-muted-foreground"
														aria-hidden
													/>
													{r.agent_id ? r.agent : "agent deleted"}
													<span className="font-sans text-muted-foreground text-xs">
														agent
													</span>
												</span>
											</TableCell>
										)}
										<TableCell className="max-w-96 truncate">
											{runFrom(r)}
										</TableCell>
										<TableCell className="font-mono">
											{r.destination ?? "—"}
										</TableCell>
										<TableCell>
											<RunState run={r} />
										</TableCell>
										<TableCell className="text-right tabular-nums">
											{r.steps}
										</TableCell>
										<TableCell className="text-right tabular-nums">
											{r.state === "running" ? "—" : r.tokens.toLocaleString()}
										</TableCell>
									</TableRow>
								))}
							</TableBody>
						</Table>
					</div>
					<Pager
						page={filters.page}
						total={runs.data.total}
						onPage={(p) => set("page", p ? String(p) : "")}
					/>
					<p className="text-muted-foreground text-sm">
						Every agent's runs, the assistant's conversations among them. A row
						opens its trace.
					</p>
				</>
			)}
		</div>
	);
}

/** Previous and next, and which rows these are of how many; `size` rows a page. */
export function Pager({
	page,
	total,
	onPage,
	size = RUNS_PAGE,
}: {
	page: number;
	total: number;
	onPage: (page: number) => void;
	size?: number;
}) {
	const first = page * size + 1;
	const last = Math.min(total, (page + 1) * size);
	if (total <= size) return null;
	return (
		<div className="flex items-center justify-end gap-2 text-sm">
			<span className="text-muted-foreground">
				{first}–{last} of {total.toLocaleString()}
			</span>
			<Button
				size="sm"
				variant="outline"
				disabled={page === 0}
				onClick={() => onPage(page - 1)}
			>
				Previous
			</Button>
			<Button
				size="sm"
				variant="outline"
				disabled={last >= total}
				onClick={() => onPage(page + 1)}
			>
				Next
			</Button>
		</div>
	);
}
