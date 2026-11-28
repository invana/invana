/**
 * Health › Performance (HE-3): how fast each query shape of a model runs, and
 * the index the model could declare for it. A shape is a plan with its values
 * taken out, so a thousand calls of one generated query are one row. Opening
 * a shape shows its plan in model names, its callers and its advice; Add index
 * to draft declares the index in the model's draft (publishing creates it).
 * The engine counts every number.
 */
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
import { Plus, X } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { explorePaths } from "@/explore/paths";
import { callersText, HealthPickers, useHealthScope } from "./Health";
import {
	type Advice,
	type ModelPerformance,
	type ShapeTiming,
	useAdopt,
	useModel,
	useModelPerformance,
} from "./queries";

const ms = (n: number | null | undefined) =>
	n == null ? "—" : `${Math.round(n).toLocaleString()} ms`;

/** Declare the advised index in its model's draft, by the type's label and the property's database key. */
function AddIndex({ graph, advice }: { graph: string; advice: Advice }) {
	const model = useModel(graph, advice.model).data;
	const adopt = useAdopt(graph);
	const version = model?.draft_version ?? model?.active_version;
	const type = version?.node_types.find((t) => t.name === advice.type);
	const prop = type?.properties.find((p) => p.name === advice.property);
	return (
		<div className="flex flex-col gap-2">
			<div className="flex items-center gap-2">
				<span className="flex-1 text-muted-foreground">
					Advice: a {advice.index} index on {advice.type}.{advice.property}
				</span>
				<Button
					size="xs"
					disabled={!type || !prop || adopt.isPending || adopt.isSuccess}
					onClick={() =>
						type &&
						prop &&
						adopt.mutate({
							model: advice.model,
							index: {
								label: type.label,
								keys: [prop.property ?? prop.name],
								kind: advice.index,
							},
						})
					}
				>
					<Plus /> {adopt.isSuccess ? "Added to draft" : "Add index to draft"}
				</Button>
			</div>
			{adopt.error && (
				<ErrorAlert error={adopt.error} title="That didn't work" />
			)}
		</div>
	);
}

function Shape({
	graph,
	shape,
	onClose,
}: {
	graph: string;
	shape: ShapeTiming;
	onClose: () => void;
}) {
	return (
		<section
			aria-label="A query shape"
			className="flex flex-col rounded-control border"
		>
			<div className="flex items-center gap-2 border-b px-3 py-2.5">
				<span className="font-semibold">A query shape</span>
				<span className="text-muted-foreground">
					{count(shape.runs, "call")} · p95 {ms(shape.p95_ms)}
				</span>
				<span className="flex-1" />
				<Button
					variant="ghost"
					size="icon-xs"
					aria-label="Close"
					onClick={onClose}
				>
					<X />
				</Button>
			</div>
			<pre className="whitespace-pre-wrap border-b px-3 py-2.5 font-mono text-xs">
				{shape.summary}
			</pre>
			<div className="flex flex-col gap-1 border-b px-3 py-2.5">
				<span className="text-muted-foreground text-sm">Callers</span>
				<span>{callersText(shape.callers)}</span>
				{shape.failed > 0 && (
					<span className="text-destructive">
						{count(shape.failed, "failed run")}
					</span>
				)}
			</div>
			<div className="flex flex-col gap-3 px-3 py-2.5">
				{shape.advice.length ? (
					shape.advice.map((a) => (
						<AddIndex
							key={`${a.model}.${a.type}.${a.property}`}
							graph={graph}
							advice={a}
						/>
					))
				) : (
					<span className="text-muted-foreground">
						{shape.filters
							? "No advice: every property it filters on is a key, unique or indexed."
							: "No filters, so no index to advise."}
					</span>
				)}
			</div>
		</section>
	);
}

function Performance({
	graph,
	perf,
}: {
	graph: string;
	perf: ModelPerformance;
}) {
	const [open, setOpen] = useState<string | null>(null);
	const shape = perf.shapes.find((s) => s.shape_hash === open);
	const top = perf.errors[0];
	return (
		<>
			<MetricGrid columns={5}>
				<MetricTile
					label="Queries"
					value={perf.runs.toLocaleString()}
					caption={`in ${perf.days} days`}
				/>
				<MetricTile
					label="p50 · p95"
					value={`${ms(perf.p50_ms).replace(" ms", "")} · ${ms(perf.p95_ms)}`}
					caption={`graph p95 is ${ms(perf.graph_p95_ms)}`}
				/>
				<MetricTile
					label="Slow shapes"
					value={perf.slow}
					tone={perf.slow ? "warning" : undefined}
					caption="p95 over 500 ms"
				/>
				<MetricTile
					label="Errors"
					value={perf.failed}
					tone={perf.failed ? "error" : undefined}
					caption={top ? `${top.code} most` : "none"}
				/>
				<MetricTile
					label="Advice"
					value={perf.advice.length}
					caption={`${count(perf.advice.length, "index", "indexes")} to add`}
				/>
			</MetricGrid>
			<div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
				<section className="flex flex-col gap-2">
					<h2 className="font-semibold text-sm">Query shapes</h2>
					<div className="rounded-control border">
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Shape</TableHead>
									<TableHead>Calls</TableHead>
									<TableHead>Rows</TableHead>
									<TableHead>p95</TableHead>
									<TableHead>Callers</TableHead>
									<TableHead>Advice</TableHead>
								</TableRow>
							</TableHeader>
							<TableBody>
								{perf.shapes.map((s) => (
									<TableRow
										key={s.shape_hash}
										data-state={s.shape_hash === open ? "selected" : undefined}
									>
										<TableCell>
											<Button
												variant="link"
												size="xs"
												className="h-auto whitespace-normal p-0 text-left font-mono"
												onClick={() => setOpen(s.shape_hash)}
											>
												{s.summary}
											</Button>
										</TableCell>
										<TableCell>{s.runs.toLocaleString()}</TableCell>
										<TableCell>{s.avg_rows.toLocaleString()}</TableCell>
										<TableCell className={s.slow ? "text-warning" : undefined}>
											{ms(s.p95_ms)}
										</TableCell>
										<TableCell>
											{s.callers.top.map((c) => c.name).join(" · ") || "—"}
										</TableCell>
										<TableCell>
											{s.advice.length ? (
												<Badge variant="soft" size="xs" tone="warning">
													index
												</Badge>
											) : (
												"—"
											)}
										</TableCell>
									</TableRow>
								))}
							</TableBody>
						</Table>
					</div>
					<span className="text-muted-foreground text-sm">
						A shape is a query with its values taken out, so a thousand calls of
						one generated query are one row. Advice is a draft change, never a
						write to the database.
					</span>
				</section>
				{shape && (
					<Shape graph={graph} shape={shape} onClose={() => setOpen(null)} />
				)}
			</div>
		</>
	);
}

export function PerformancePage() {
	const { graph = "" } = useParams();
	const navigate = useNavigate();
	const scope = useHealthScope(graph);
	const perf = useModelPerformance(graph, scope.model, scope.days);

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Performance"
				lead="How fast each query shape runs, and the index it could use. Advice is a draft change."
				actions={<HealthPickers scope={scope} />}
			/>
			{!scope.model ? (
				<EmptyState
					title="No models yet"
					description="Performance times a model's queries."
				/>
			) : perf.isPending ? (
				<Loading />
			) : perf.isError ? (
				<ErrorAlert error={perf.error} onRetry={() => void perf.refetch()} />
			) : perf.data.runs === 0 ? (
				<EmptyState
					title="No queries to time yet"
					description={`Each query shape's p50, p95 and advice appear once plans run against ${perf.data.model}.`}
					actions={
						<Button
							size="sm"
							onClick={() => navigate(explorePaths.home(graph))}
						>
							Open Explore
						</Button>
					}
				/>
			) : (
				<Performance graph={graph} perf={perf.data} />
			)}
		</div>
	);
}
