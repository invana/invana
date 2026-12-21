/**
 * Health › Overview (HE-0), where Health opens: a year of queries as an
 * activity grid, tiles for drift, nodes breaking a rule, queries and p95 in
 * 30 days (each opening its page), and 90-day trends of drift, breaking nodes
 * and p95. The tree picks a model (`?model=`); with none picked it is the
 * whole Graph. Every number is the engine's, from `…/activity`, the Graph and
 * its models, and the tiles' captions from its conformance, usage (or the
 * model's performance); **Check again** runs drift.
 */
import { LineChart } from "@invana/charts";
import { Button, MetricGrid, MetricTile } from "@invana/ui";
import { History, Info } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { ActivityGrid, dayName } from "./ActivityGrid";
import { when } from "./Health";
import { modelPaths } from "./paths";
import {
	type Activity,
	useActivity,
	useConformance,
	useDrift,
	useGraph,
	useGraphUsage,
	useModelPerformance,
	useModels,
} from "./queries";

const YEAR = 371;
const TREND = 90;

const ms = (n: number | null | undefined) =>
	n == null ? "—" : `${n.toLocaleString()} ms`;

function Trend({
	title,
	now,
	tone,
	days,
	value,
	format,
	empty,
}: {
	title: string;
	now: string;
	tone?: "warning";
	days: Activity["days"];
	value: (day: Activity["days"][number]) => number | null;
	format?: (n: number) => string;
	empty: ReactNode;
}) {
	return (
		<section
			aria-label={title}
			className="flex min-w-0 flex-col gap-2 border bg-card px-4 py-3"
		>
			<div className="flex items-baseline gap-2">
				<h2 className="grow font-semibold">{title}</h2>
				<span
					className={`font-semibold text-lg ${tone === "warning" ? "text-warning" : ""}`}
				>
					{now}
				</span>
			</div>
			<LineChart
				aria-label={`${title}, the last ${TREND} days`}
				values={days.map(value)}
				labels={days.map((d) => dayName(d.day))}
				format={format}
				height={64}
				empty={empty}
			/>
		</section>
	);
}

export function HealthOverviewPage() {
	const { graph = "" } = useParams();
	const [params] = useSearchParams();
	const model = params.get("model") ?? undefined;
	const info = useGraph(graph).data;
	const picked = useModels(graph).data?.find((m) => m.name === model);
	const year = useActivity(graph, YEAR, model);
	const month = useActivity(graph, 30, model);
	const check = useDrift(graph, false);
	// Graph-wide counts for the tile captions; a model's own come from its Performance.
	const conformance = useConformance(graph, !model).data;
	const usage = useGraphUsage(graph, 30, !model).data;
	const perf = useModelPerformance(graph, model ?? "", 30).data;
	const slow = model ? perf?.slow : usage?.slow;

	const drift = model ? picked?.drift : info?.drift;
	const checked = info?.drift_checked_at;
	const recheck = async () => {
		await check.refetch();
		void year.refetch();
	};

	const body = () => {
		if (year.error)
			return <ErrorAlert error={year.error} onRetry={() => year.refetch()} />;
		if (!year.data || !month.data) return <Loading />;
		const { days, totals } = year.data;
		const last = month.data.totals;
		const trend = days.slice(-TREND);
		// The Graph's count from its last check; a model's from its last day with one, both as the engine stored them.
		const breaking = model
			? ([...days].reverse().find((d) => d.breaking != null)?.breaking ?? null)
			: (info?.breaking ?? null);
		return (
			<>
				<MetricGrid columns={4}>
					<MetricTile
						label="Drift"
						value={drift == null ? "—" : drift.toLocaleString()}
						caption={
							<Link to={modelPaths.database(graph)}>
								{drift == null ? "Not checked yet" : "Open Database"}
							</Link>
						}
						tone={drift ? "warning" : undefined}
						flagged={!!drift}
					/>
					<MetricTile
						label="Nodes breaking a rule"
						value={breaking == null ? "—" : breaking.toLocaleString()}
						caption={
							breaking == null ? (
								<Link to={modelPaths.conformance(graph)}>Not checked yet</Link>
							) : (
								<>
									{!model && conformance
										? `in ${count(conformance.breaking_types, "type")} · `
										: ""}
									<Link to={modelPaths.conformance(graph)}>
										Open Conformance
									</Link>
								</>
							)
						}
						tone={breaking ? "warning" : undefined}
						flagged={!!breaking}
					/>
					<MetricTile
						label="Queries, 30 days"
						value={last.queries.toLocaleString()}
						caption={
							<>
								{last.refused.toLocaleString()} refused ·{" "}
								<Link to={modelPaths.usage(graph, model)}>Open Usage</Link>
							</>
						}
					/>
					<MetricTile
						label="p95, 30 days"
						value={ms(last.p95_ms)}
						caption={
							<>
								{slow == null ? "" : `${count(slow, "slow shape")} · `}
								<Link to={modelPaths.performance(graph, model)}>
									Open Performance
								</Link>
							</>
						}
					/>
				</MetricGrid>
				<ActivityGrid
					title="Queries per day"
					summary={[
						"the last 53 weeks",
						count(totals.queries, "query", "queries"),
						`${count(totals.refused_days, "day")} with refusals`,
					].join(" · ")}
					days={days}
					value={(d) => d.queries}
					marked={(d) => d.refused > 0}
					label={(d) =>
						[
							dayName(d.day),
							count(d.queries, "query", "queries"),
							...(d.refused ? [`${d.refused.toLocaleString()} refused`] : []),
						].join(" · ")
					}
				/>
				<div className="grid grid-cols-3 gap-4">
					<Trend
						title="Drift"
						now={drift == null ? "—" : drift.toLocaleString()}
						tone={drift ? "warning" : undefined}
						days={trend}
						value={(d) => d.drift ?? null}
						empty="No drift check in 90 days"
					/>
					<Trend
						title="Nodes breaking a rule"
						now={breaking == null ? "—" : breaking.toLocaleString()}
						tone={breaking ? "warning" : undefined}
						days={trend}
						value={(d) => d.breaking ?? null}
						empty="No conformance check in 90 days"
					/>
					<Trend
						title="p95"
						now={ms(last.p95_ms)}
						days={trend}
						value={(d) => d.p95_ms ?? null}
						format={(n) => `${n} ms`}
						empty="No queries in 90 days"
					/>
				</div>
				<p className="flex items-center gap-2 border px-3 py-2 text-muted-foreground text-sm">
					<Info className="size-3.5 shrink-0" />
					Counted by the engine as each query, load and check settles, and kept
					for ever. Only what goes through Invana: a write straight to the
					database shows as drift or conformance, never as activity.
				</p>
			</>
		);
	};

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Health"
				inline
				lead={[graph, model ?? "every model", `checked ${when(checked)}`].join(
					" · ",
				)}
				actions={
					<>
						{model && (
							<Button size="sm" variant="ghost" asChild>
								<Link to={modelPaths.health(graph)}>Every model</Link>
							</Button>
						)}
						<Button
							size="sm"
							variant="outline"
							onClick={recheck}
							disabled={check.isFetching}
						>
							<History /> Check again
						</Button>
					</>
				}
			/>
			{body()}
		</div>
	);
}
