/**
 * Access › Activity › Dashboard (AC-8): the person's own runs, from their data's side, for a window and
 * one Graph or every Graph. Totals; steps sent by hour, Private vs Cloud; refusals by reason with where to
 * fix each (one refusal opens its run); what agents wrote and until when; the most-sent fields, marked
 * where a cap held one back (a number opens Events); and every agent, one with no steps a zero row
 * (**Runs ›** opens Agents › Runs). **Export evidence** saves the signed pack for the window, after a fresh sign-in.
 *
 * Every figure is the engine's (`GET /api/activity/summary`); this page only formats it.
 */

import { StackedBarChartV } from "@invana/charts";
import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import {
	Badge,
	Button,
	EmptyState,
	MetricGrid,
	MetricTile,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Bot } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { agentPaths } from "@/agents/paths";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { count } from "@/app/PageTitle";
import { TableSection } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { tokens } from "@/conversations/format";
import { useGraphs } from "@/model/queries";
import {
	ActivityHeader,
	refusalWords,
	useWindow,
	windowWords,
} from "./ActivityHeader";
import {
	exportEvidence,
	type Summary,
	useSummary,
	type Window,
} from "./activityQueries";
import { Named } from "./parts";
import { accessPaths } from "./paths";

const SERIES = [
	{ key: "private", label: "Private", color: "var(--color-success)" },
	{ key: "cloud", label: "Cloud", color: "var(--color-warning)" },
];

/** Events, narrowed by the given filters, in the same window. */
function eventsAt(
	when: Window,
	filters: Record<string, string | null | undefined>,
) {
	const q = new URLSearchParams();
	if (when !== "today") q.set("when", when);
	for (const [k, v] of Object.entries(filters)) if (v) q.set(k, v);
	const s = q.toString();
	return `${accessPaths.events()}${s ? `?${s}` : ""}`;
}

/** "before 10:00": the hour after a write, with its day when the window is longer than today. */
function before(at: string, when: Window): string {
	const d = new Date(at);
	d.setMinutes(60, 0, 0);
	return `before ${d.toLocaleString([], {
		...(when === "today" ? {} : { day: "numeric", month: "short" }),
		hour: "2-digit",
		minute: "2-digit",
	})}`;
}

function AgentName({ name }: { name: string | null }) {
	return (
		<Named icon={<Bot aria-hidden />} name={name ?? "no agent"} kind="agent" />
	);
}

export function ActivityPage() {
	const when = useWindow();
	const [params, setParams] = useSearchParams();
	const graph = params.get("graph") ?? "";
	const graphs = useGraphs();
	const summary = useSummary(when, graph);
	const fresh = useFreshSignIn();
	const [exporting, setExporting] = useState(false);
	const [error, setError] = useState<unknown>(null);

	const setGraph = (next: string) =>
		setParams(
			(now) => {
				const p = new URLSearchParams(now);
				if (next === "all") p.delete("graph");
				else p.set("graph", next);
				return p;
			},
			{ replace: true },
		);

	const evidence = async () => {
		setError(null);
		setExporting(true);
		try {
			await fresh.run(() => exportEvidence(when));
		} catch (e) {
			setError(e);
		} finally {
			setExporting(false);
		}
	};

	return (
		<div className="flex h-full flex-col bg-card">
			<ActivityHeader
				tab="dashboard"
				lead="every run, from your data's side"
				when={when}
				actions={
					<>
						<Select value={graph || "all"} onValueChange={setGraph}>
							<SelectTrigger aria-label="Graph" className="w-48">
								<SelectValue />
							</SelectTrigger>
							<SelectContent>
								<SelectItem value="all">Graph: All</SelectItem>
								{graphs.data?.map((g) => (
									<SelectItem key={g.name} value={g.name}>
										Graph: {g.name}
									</SelectItem>
								))}
							</SelectContent>
						</Select>
						<Button
							size="sm"
							variant="outline"
							disabled={exporting}
							onClick={evidence}
						>
							Export evidence
						</Button>
					</>
				}
			/>
			<div className="min-h-0 flex-1 overflow-auto">
				<div className="flex flex-col gap-4 px-6 pt-4 pb-24">
					{error != null && (
						<ErrorAlert error={error} title="The evidence pack didn't export" />
					)}
					{summary.isPending ? (
						<Loading />
					) : summary.isError ? (
						<ErrorAlert
							error={summary.error}
							onRetry={() => summary.refetch()}
						/>
					) : (
						<Dashboard summary={summary.data} when={when} />
					)}
					{fresh.dialog}
				</div>
			</div>
		</div>
	);
}

/** Today's hours on a fixed axis, 00 to 23 in local time, an hour with nothing sent drawn as zero. */
function dayAxis(byHour: Summary["by_hour"]) {
	const hours = Array.from({ length: 24 }, (_, h) => ({
		label: String(h).padStart(2, "0"),
		values: { private: 0, cloud: 0 },
	}));
	for (const h of byHour) {
		const at = hours[new Date(h.hour).getHours()];
		if (!at) continue;
		at.values.private += h.private;
		at.values.cloud += h.cloud;
	}
	return hours;
}

function Dashboard({ summary, when }: { summary: Summary; when: Window }) {
	const t = summary.totals;
	// The longest bar in Most-sent fields: each bar is drawn against it.
	const fieldMax = Math.max(
		1,
		...summary.fields.flatMap((f) => [f.private, f.cloud]),
	);
	if (t.steps === 0)
		return (
			<EmptyState
				title={`No steps ${windowWords(when)}`}
				description="Every LLM call, tool call, query and file read or write an agent makes shows here."
			/>
		);
	return (
		<>
			<MetricGrid>
				<MetricTile
					label="Runs"
					value={t.runs.toLocaleString()}
					caption={count(t.steps, "step")}
				/>
				<MetricTile
					label="Sent to Cloud"
					value={t.sent_to_cloud.toLocaleString()}
					tone={t.sent_to_cloud > 0 ? "warning" : undefined}
					caption="steps"
				/>
				<MetricTile
					label="Files written"
					value={t.files_written.toLocaleString()}
					caption={`tokens ${tokens(t.tokens_in, t.tokens_out)}`}
				/>
				<MetricTile
					label="Refused"
					value={t.refused.toLocaleString()}
					tone={t.refused > 0 ? "error" : undefined}
					caption="steps"
				/>
			</MetricGrid>

			<div className="grid grid-cols-[minmax(0,1fr)_620px] items-start gap-5">
				<div className="flex min-w-0 flex-col gap-4">
					<TableSection
						title="Sent by hour"
						aside={`${windowWords(when)} · Private vs Cloud`}
						body="card"
					>
						<StackedBarChartV
							series={SERIES}
							data={
								when === "today"
									? dayAxis(summary.by_hour)
									: summary.by_hour.map((h) => ({
											label: new Date(h.hour).toLocaleString([], {
												day: "numeric",
												month: "short",
												hour: "2-digit",
												minute: "2-digit",
											}),
											values: { private: h.private, cloud: h.cloud },
										}))
							}
							empty="Nothing was sent to an LLM or a tool."
						/>
					</TableSection>
					<TableSection
						title="Refused"
						aside={
							<span className="text-muted-foreground text-sm">
								a policy gap, or an agent doing more than its job
							</span>
						}
					>
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Reason</TableHead>
									<TableHead className="text-right">Count</TableHead>
									<TableHead>Agent</TableHead>
									<TableHead />
								</TableRow>
							</TableHeader>
							<TableBody>
								{summary.refused.map((r) => (
									<TableRow
										key={`${r.refusal}-${r.side}-${r.target}-${r.destination}-${r.agent_id}`}
									>
										<TableCell>
											<div>{refusalWords(r.refusal, r.side)}</div>
											<div className="font-mono text-muted-foreground text-xs">
												{r.target}
												{r.destination && ` on ${r.destination}`}
											</div>
										</TableCell>
										<TableCell className="text-right tabular-nums">
											{r.steps.toLocaleString()}
										</TableCell>
										<TableCell>
											<AgentName name={r.agent} />
										</TableCell>
										<TableCell className="text-right">
											{r.side === "cap" && r.agent_id ? (
												<Button asChild size="sm" variant="outline">
													<Link
														to={accessPaths.check(
															r.agent_id,
															r.destination_id ?? undefined,
														)}
													>
														Check access
													</Link>
												</Button>
											) : r.steps === 1 && r.last_run_id ? (
												<Button asChild size="sm" variant="outline">
													<Link to={agentPaths.run(r.last_run_id)}>
														The run
													</Link>
												</Button>
											) : (
												<Button asChild size="sm" variant="outline">
													<Link
														to={eventsAt(when, {
															agent: r.agent_id,
															state: "refused",
														})}
													>
														Events
													</Link>
												</Button>
											)}
										</TableCell>
									</TableRow>
								))}
								{summary.refused.length === 0 && (
									<TableRow>
										<TableCell colSpan={4} className="text-muted-foreground">
											Nothing was refused.
										</TableCell>
									</TableRow>
								)}
							</TableBody>
						</Table>
					</TableSection>
					<TableSection
						title="Writes"
						aside={
							<span className="text-muted-foreground text-sm">
								what agents changed
							</span>
						}
					>
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Where</TableHead>
									<TableHead>By</TableHead>
									<TableHead className="text-right">Files</TableHead>
									<TableHead />
								</TableRow>
							</TableHeader>
							<TableBody>
								{summary.writes.map((w) => (
									<TableRow key={`${w.destination}-${w.path}-${w.agent_id}`}>
										<TableCell className="font-mono">
											{w.destination ?? "—"} › {w.path}
										</TableCell>
										<TableCell>
											<AgentName name={w.agent} />
										</TableCell>
										<TableCell className="text-right tabular-nums">
											{w.steps.toLocaleString()}
											<span className="text-muted-foreground">
												{" "}
												· {before(w.last_at, when)}
											</span>
										</TableCell>
										<TableCell className="text-right">
											<Button asChild size="sm" variant="outline">
												<Link
													to={eventsAt(when, {
														agent: w.agent_id,
														kind: "file_write",
													})}
												>
													Events
												</Link>
											</Button>
										</TableCell>
									</TableRow>
								))}
								{summary.writes.length === 0 && (
									<TableRow>
										<TableCell colSpan={4} className="text-muted-foreground">
											No agent wrote a file.
										</TableCell>
									</TableRow>
								)}
							</TableBody>
						</Table>
					</TableSection>
				</div>
				<div className="flex min-w-0 flex-col gap-4">
					<TableSection
						title="Most-sent fields"
						aside={
							<span className="text-muted-foreground text-sm">
								steps that carried each field · a number opens Events
							</span>
						}
					>
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Field</TableHead>
									<TableHead>Private</TableHead>
									<TableHead>Cloud</TableHead>
								</TableRow>
							</TableHeader>
							<TableBody>
								{summary.fields.map((f) => (
									<TableRow key={f.target}>
										<TableCell className="font-mono">{f.target}</TableCell>
										{(
											[
												[f.private, f.capped_private],
												[f.cloud, f.capped_cloud],
											] as const
										).map(([n, capped], i) => (
											<TableCell
												// biome-ignore lint/suspicious/noArrayIndexKey: two fixed columns
												key={i}
												className="whitespace-nowrap tabular-nums"
											>
												<span className="inline-flex items-center gap-2">
													<span aria-hidden className="h-2 w-[120px] bg-muted">
														<span
															className={`block h-full ${i === 0 ? "bg-success" : "bg-warning"}`}
															style={{ width: `${(100 * n) / fieldMax}%` }}
														/>
													</span>
													<Link
														to={eventsAt(when, { field: f.target })}
														className="hover:underline"
													>
														{n.toLocaleString()}
													</Link>
												</span>
												{capped && (
													<span className="text-muted-foreground">
														{" "}
														· capped
													</span>
												)}
											</TableCell>
										))}
									</TableRow>
								))}
								{summary.fields.length === 0 && (
									<TableRow>
										<TableCell colSpan={3} className="text-muted-foreground">
											No field was sent.
										</TableCell>
									</TableRow>
								)}
							</TableBody>
						</Table>
					</TableSection>
					<TableSection
						title="By agent"
						aside={
							<span className="text-muted-foreground text-sm">
								Runs › opens Agents › Runs
							</span>
						}
					>
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Agent</TableHead>
									<TableHead className="text-right">Runs</TableHead>
									<TableHead className="text-right">To Cloud</TableHead>
									<TableHead className="text-right">Wrote</TableHead>
									<TableHead className="text-right">Refused</TableHead>
									<TableHead />
								</TableRow>
							</TableHeader>
							<TableBody>
								{summary.agents.map((a) => (
									<TableRow key={a.agent_id ?? a.agent}>
										<TableCell>
											<AgentName name={a.agent || null} />
										</TableCell>
										<TableCell className="text-right tabular-nums">
											{a.runs.toLocaleString()}
										</TableCell>
										{a.steps === 0 ? (
											<TableCell colSpan={4}>
												{a.sees_nothing && (
													<Badge variant="soft" size="sm" tone="muted">
														Sees nothing
													</Badge>
												)}
											</TableCell>
										) : (
											<AgentFigures agent={a} />
										)}
									</TableRow>
								))}
							</TableBody>
						</Table>
					</TableSection>
				</div>
			</div>
		</>
	);
}

/** An agent's figures past its runs: to Cloud, wrote, refused and **Runs ›**. */
function AgentFigures({ agent: a }: { agent: Summary["agents"][number] }) {
	return (
		<>
			<TableCell className="text-right tabular-nums">
				{a.to_cloud.toLocaleString()}
			</TableCell>
			<TableCell className="text-right tabular-nums">
				{a.wrote.toLocaleString()}
			</TableCell>
			<TableCell className="text-right tabular-nums">
				{a.refused.toLocaleString()}
			</TableCell>
			<TableCell className="text-right">
				{a.agent_id && (
					<Link
						to={agentPaths.runs(a.agent_id)}
						className="text-info text-sm hover:underline"
					>
						Runs ›
					</Link>
				)}
			</TableCell>
		</>
	);
}
