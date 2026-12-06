/**
 * Access › Activity › Events (AC-9): every step of the person's runs (LLM calls, tool calls, queries, file
 * reads and writes, refusals), newest first. Filters (agent, when, kind, state, field, sent to, duration)
 * and the page live in the address; the engine filters, counts steps and runs, and pages. A row opens the
 * event in the right sheet: exactly what was sent, after a fresh sign-in, and its run. **Export these**
 * saves every step the filters match as CSV.
 */

import {
	Button,
	EmptyState,
	MultiFilterChip,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useState } from "react";
import { useSearchParams } from "react-router";
import { STEP_KINDS, StepKind } from "@/agents/parts";
import { useAgents } from "@/agents/queries";
import { Pager } from "@/agents/RunsPage";
import { count } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { ActivityEventSheet } from "./ActivityEventSheet";
import { ActivityHeader, refusalWords, useWindow } from "./ActivityHeader";
import {
	type ActivityEvent,
	EVENTS_PAGE,
	type EventFilters,
	exportEvents,
	useEvents,
	useSummary,
} from "./activityQueries";
import { useDestinations } from "./checkQueries";

const STATES = [
	{ value: "sent", label: "allowed" },
	{ value: "refused", label: "refused" },
	{ value: "failed", label: "failed" },
	{ value: "open", label: "not sent yet" },
];
const DURATIONS = [
	{ value: "1000", label: "over 1 s" },
	{ value: "5000", label: "over 5 s" },
	{ value: "30000", label: "over 30 s" },
];
const TONE = {
	sent: "text-success",
	refused: "text-destructive",
	failed: "text-destructive",
	open: "text-muted-foreground",
} as const;

/** An event's time as the boards write it: `09:02:18` today, else the date too. */
function clock(iso: string): string {
	const at = new Date(iso);
	const time = at.toLocaleTimeString([], {
		hourCycle: "h23",
		hour: "2-digit",
		minute: "2-digit",
		second: "2-digit",
	});
	return new Date().toDateString() === at.toDateString()
		? time
		: `${at.toLocaleDateString([], { day: "numeric", month: "short" })} ${time}`;
}

type Key = Exclude<keyof EventFilters, "when" | "page"> | "page" | "event";

/** What a row carried: its fields, a query's rows, or for a refusal what was refused and why. */
function carried(e: ActivityEvent): string {
	if (e.state === "refused") return `${e.name} · ${refusalWords(e.refusal)}`;
	if (e.rows != null) return count(e.rows, "row");
	return e.carried.length ? e.carried.join(", ") : e.name;
}

export function EventsPage() {
	const when = useWindow();
	const [params, setParams] = useSearchParams();
	const filters: EventFilters = {
		when,
		agent: params.get("agent") ?? "",
		kind: (params.get("kind") ?? "") as EventFilters["kind"],
		state: (params.get("state") ?? "") as EventFilters["state"],
		destination: params.get("to") ?? "",
		field: params.get("field") ?? "",
		min_ms: params.get("min_ms") ?? "",
		page: Number(params.get("page") ?? 0) || 0,
	};
	const open = params.get("event");
	const agents = useAgents();
	const destinations = useDestinations();
	const events = useEvents(filters);
	// The fields the window's steps carried most, to filter by one; the engine's own top list.
	const fields = useSummary(when, "");
	const [exporting, setExporting] = useState(false);
	const [error, setError] = useState<unknown>(null);

	const download = async () => {
		setError(null);
		setExporting(true);
		try {
			await exportEvents(filters);
		} catch (e) {
			setError(e);
		} finally {
			setExporting(false);
		}
	};

	/** Change one filter; any change but the page or the open event goes back to the first page. */
	const set = (key: Key, value: string) =>
		setParams(
			(now) => {
				const next = new URLSearchParams(now);
				const name = key === "destination" ? "to" : key;
				if (value) next.set(name, value);
				else next.delete(name);
				if (key !== "page" && key !== "event") next.delete("page");
				return next;
			},
			{ replace: key !== "event" },
		);
	const one = (value: string) => (value ? [value] : []);

	return (
		<div className="flex h-full flex-col bg-card">
			<ActivityHeader
				tab="events"
				lead="every step of every run: LLM calls, tool calls, queries, file reads and writes, refusals"
				when={when}
				actions={
					<Button
						size="sm"
						variant="outline"
						disabled={exporting || !events.data?.total}
						onClick={download}
					>
						Export these
					</Button>
				}
			/>
			<div className="flex min-h-0 flex-1">
				<div className="min-h-0 min-w-0 flex-1 overflow-auto">
					<div className="flex flex-col gap-4 px-6 pt-4 pb-24">
						{error != null && (
							<ErrorAlert error={error} title="The events didn't export" />
						)}
						<div className="flex flex-wrap items-center gap-2">
							<MultiFilterChip
								label="Agent"
								multiple={false}
								options={(agents.data ?? []).map((a) => ({
									value: a.id,
									label: a.name,
								}))}
								value={one(filters.agent)}
								onChange={(v) => set("agent", v[0] ?? "")}
							/>
							<MultiFilterChip
								label="Kind"
								multiple={false}
								options={STEP_KINDS}
								value={one(filters.kind)}
								onChange={(v) => set("kind", v[0] ?? "")}
							/>
							<MultiFilterChip
								label="State"
								multiple={false}
								options={STATES}
								value={one(filters.state)}
								onChange={(v) => set("state", v[0] ?? "")}
							/>
							<MultiFilterChip
								label="Field"
								multiple={false}
								options={[
									...new Set([
										...(filters.field ? [filters.field] : []),
										...(fields.data?.fields ?? []).map((f) => f.target),
									]),
								].map((t) => ({ value: t, label: t }))}
								value={one(filters.field)}
								onChange={(v) => set("field", v[0] ?? "")}
							/>
							<MultiFilterChip
								label="Sent to"
								multiple={false}
								options={(destinations.data ?? []).map((d) => ({
									value: d.id,
									label: d.name,
								}))}
								value={one(filters.destination)}
								onChange={(v) => set("destination", v[0] ?? "")}
							/>
							<MultiFilterChip
								label="Took"
								multiple={false}
								options={DURATIONS}
								value={one(filters.min_ms)}
								onChange={(v) => set("min_ms", v[0] ?? "")}
							/>
							<span className="flex-1" />
							{events.data && (
								<span className="text-muted-foreground text-sm">
									{count(events.data.total, "event")} in{" "}
									{count(events.data.runs, "run")}
								</span>
							)}
						</div>
						{events.isPending ? (
							<Loading />
						) : events.isError ? (
							<ErrorAlert
								error={events.error}
								onRetry={() => events.refetch()}
							/>
						) : events.data.events.length === 0 ? (
							<EmptyState
								title="No events"
								description="Every step an agent takes shows here: what it sent, where, and whether it was allowed."
							/>
						) : (
							<>
								<div className="border">
									<Table>
										<TableHeader>
											<TableRow>
												<TableHead>Time</TableHead>
												<TableHead>Kind</TableHead>
												<TableHead>To</TableHead>
												<TableHead>Carried</TableHead>
												<TableHead />
											</TableRow>
										</TableHeader>
										<TableBody>
											{events.data.events.map((e) => (
												<TableRow
													key={e.id}
													data-state={open === e.id ? "selected" : undefined}
													className="cursor-pointer"
													onClick={() => set("event", e.id)}
												>
													<TableCell className="whitespace-nowrap tabular-nums">
														<button
															type="button"
															className="text-muted-foreground text-sm hover:underline"
															onClick={() => set("event", e.id)}
														>
															{clock(e.created_at)}
														</button>
													</TableCell>
													<TableCell>
														<StepKind
															kind={e.kind}
															refused={e.state === "refused"}
														/>
													</TableCell>
													<TableCell className="whitespace-nowrap font-mono">
														{e.destination ?? "—"}
													</TableCell>
													<TableCell className="w-full max-w-0 truncate">
														{carried(e)}
													</TableCell>
													<TableCell
														className={`whitespace-nowrap ${TONE[e.state]}`}
													>
														{STATES.find((s) => s.value === e.state)?.label}
													</TableCell>
												</TableRow>
											))}
										</TableBody>
									</Table>
								</div>
								<Pager
									page={filters.page}
									total={events.data.total}
									size={EVENTS_PAGE}
									onPage={(p) => set("page", p ? String(p) : "")}
								/>
							</>
						)}
					</div>
				</div>
				{open && (
					<ActivityEventSheet
						key={open}
						id={open}
						onClose={() => set("event", "")}
					/>
				)}
			</div>
		</div>
	);
}
