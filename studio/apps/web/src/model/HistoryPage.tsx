/**
 * Model › History: the Graph's changes, newest first, 25 a page, grouped by
 * day: the time, what, who (the person; a badge for an API key or the
 * assistant) and a link to the thing. Above the list, a year of changes as an
 * activity grid;
 * **Export CSV** downloads every change the filters match. The
 * tree column holds the filters (`?action=` a category, `?model=`); the engine
 * pages the list and counts every number.
 */
import {
	Badge,
	Button,
	EmptyState,
	Eyebrow,
	linkVariants,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Download } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { clock, when } from "@/app/ago";
import { count, PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { ActivityGrid, dayName } from "./ActivityGrid";
import { CATEGORIES, describeEvent, Who } from "./history";
import {
	downloadHistory,
	type HistoryEvent,
	type HistoryFilter,
	useActivity,
	useHistory,
} from "./queries";

const YEAR = 371;
const PAGE = 25;

/** The filter a URL's `?action=` and `?model=` mean. */
export function historyFilter(params: URLSearchParams): HistoryFilter {
	const category = CATEGORIES.find((c) => c.id === params.get("action"));
	return {
		action: category?.actions,
		model: params.get("model") ?? undefined,
	};
}

/** An event's local day as `when` words it without the time: `Today`, `Yesterday`, `Mon` within the week, else `12 Nov 2026`. */
function dayLabel(at: string): string {
	return when(at).replace(` ${clock(at)}`, "");
}

function groupByDay(events: HistoryEvent[]): [string, HistoryEvent[]][] {
	const days: [string, HistoryEvent[]][] = [];
	for (const e of events) {
		const label = dayLabel(e.occurred_at);
		const last = days[days.length - 1];
		if (last?.[0] === label) last[1].push(e);
		else days.push([label, [e]]);
	}
	return days;
}

function EventsList({
	graph,
	filter,
}: {
	graph: string;
	filter: HistoryFilter;
}) {
	const [after, setAfter] = useState<{ offset: number; until?: string }[]>([]);
	const here = after[after.length - 1] ?? { offset: 0 };
	const page = useHistory(graph, filter, here.offset, here.until, PAGE);
	const data = page.data;
	const error = page.error;

	if (error)
		return <ErrorAlert error={error} onRetry={() => void page.refetch()} />;
	if (!data) return <Loading />;
	if (data.events.length === 0)
		return (
			<EmptyState
				title="Nothing here yet"
				description="Every publish, draft, delete, stitch, load and World change in this Graph shows here, newest first."
			/>
		);
	const next = here.offset + PAGE;
	return (
		<>
			{groupByDay(data.events).map(([label, events]) => (
				<section key={label} className="flex flex-col gap-2">
					<div className="flex items-center gap-2">
						<Eyebrow>{label}</Eyebrow>
						<span className="text-muted-foreground text-xs">
							{count(events.length, "change")}
						</span>
					</div>
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead className="w-24">When</TableHead>
								<TableHead>What</TableHead>
								<TableHead>Who</TableHead>
								<TableHead />
							</TableRow>
						</TableHeader>
						<TableBody>
							{events.map((e) => {
								const view = describeEvent(e, graph);
								const Icon = view.icon;
								return (
									<TableRow key={e.id}>
										<TableCell className="text-muted-foreground text-sm">
											{clock(e.occurred_at)}
										</TableCell>
										<TableCell>
											<span className="flex items-center gap-2.5">
												<span
													className={`flex size-6 shrink-0 items-center justify-center rounded-full border ${view.tone === "destructive" ? "text-destructive" : "text-muted-foreground"}`}
												>
													<Icon className="size-3.5" aria-hidden />
												</span>
												<span className="flex flex-col">
													<span className="font-semibold">{view.what}</span>
													{view.detail && (
														<span className="text-muted-foreground text-sm">
															{view.detail}
														</span>
													)}
												</span>
											</span>
										</TableCell>
										<TableCell>
											<Who
												name={e.name ?? e.username}
												apiKey={e.via === "api_key"}
												assistant={e.action.startsWith("proposal_")}
											/>
										</TableCell>
										<TableCell className="text-right">
											{view.link && (
												<Link to={view.link.to} className={linkVariants()}>
													{view.link.label}
												</Link>
											)}
										</TableCell>
									</TableRow>
								);
							})}
						</TableBody>
					</Table>
				</section>
			))}
			<div className="flex items-center justify-end gap-2">
				<span className="mr-auto text-muted-foreground text-sm">
					{here.offset + 1}–{here.offset + data.events.length} of{" "}
					{data.total.toLocaleString()}
				</span>
				<Button
					size="sm"
					variant="outline"
					disabled={!after.length}
					onClick={() => setAfter(after.slice(0, -1))}
				>
					Newer
				</Button>
				<Button
					size="sm"
					variant="outline"
					disabled={next >= data.total}
					onClick={() =>
						setAfter([
							...after,
							{ offset: next, until: data.until ?? undefined },
						])
					}
				>
					Older
				</Button>
			</div>
		</>
	);
}

export function HistoryPage() {
	const { graph = "" } = useParams();
	const [params] = useSearchParams();
	const filter = historyFilter(params);
	const category = CATEGORIES.find((c) => c.id === params.get("action"));
	const year = useActivity(graph, YEAR, filter.model);
	const all = useHistory(graph, filter, 0, undefined, PAGE);
	const [exporting, setExporting] = useState(false);

	const exportCsv = async () => {
		setExporting(true);
		try {
			await downloadHistory(graph, filter);
		} finally {
			setExporting(false);
		}
	};

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="History"
				inline
				lead={[
					all.data ? count(all.data.total, "change") : null,
					filter.model ?? "every model",
				]
					.filter(Boolean)
					.join(" · ")}
				actions={
					<Button
						size="sm"
						variant="outline"
						onClick={() => void exportCsv()}
						disabled={exporting}
					>
						<Download /> Export CSV
					</Button>
				}
			/>
			{(category || filter.model) && (
				<div className="flex items-center gap-2">
					{category && <Badge variant="outline">{category.label}</Badge>}
					{filter.model && <Badge variant="outline">{filter.model}</Badge>}
					<Link className="text-sm" to="?">
						Every change
					</Link>
				</div>
			)}
			{year.data && (
				<ActivityGrid
					title="Changes per day"
					summary={[
						"the last year",
						filter.model ?? "every model",
						"darker is busier",
					].join(" · ")}
					days={year.data.days}
					value={(d) => d.events}
					marked={() => false}
					label={(d) => [dayName(d.day), count(d.events, "change")].join(" · ")}
				/>
			)}
			<EventsList
				key={`${params.get("action")}:${params.get("model")}`}
				graph={graph}
				filter={filter}
			/>
		</div>
	);
}
