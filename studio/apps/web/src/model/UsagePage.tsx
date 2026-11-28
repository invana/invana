/**
 * Health › Usage (HE-2): is each type, property and stitch of a model read,
 * and by whom, over a window. The engine counts it from the query log and
 * names the signals (hot, unused, cold); with fewer than 50 runs on the Graph
 * it names none. With no runs in the window, the page says so and points to
 * Explore.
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
import type { ReactNode } from "react";
import { useNavigate, useParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { explorePaths } from "@/explore/paths";
import {
	callersText,
	HealthPickers,
	percent,
	useHealthScope,
	when,
} from "./Health";
import { type ModelUsage, useModelUsage } from "./queries";

type Signal = ModelUsage["types"][number]["signal"];

const SIGNAL_TONE = {
	hot: "info",
	unused: "warning",
	cold: "warning",
} as const;

function SignalBadge({ signal }: { signal: Signal }) {
	if (!signal) return <span className="text-muted-foreground">—</span>;
	return (
		<Badge variant="soft" size="xs" tone={SIGNAL_TONE[signal]}>
			{signal}
		</Badge>
	);
}

function Section({ title, children }: { title: string; children: ReactNode }) {
	return (
		<section className="flex flex-col gap-2">
			<h2 className="font-semibold text-sm">{title}</h2>
			<div className="rounded-control border">{children}</div>
		</section>
	);
}

/** `3 agents · 2 api keys · 1 person`, from the engine's distinct callers by kind. */
function kindsText(kinds: ModelUsage["caller_kinds"]): string {
	const nouns = {
		user: ["person", "people"],
		api_key: ["api key", "api keys"],
		agent: ["agent", "agents"],
	} as const;
	return Object.entries(kinds)
		.map(([k, n]) => {
			const [one, many] = nouns[k as keyof typeof nouns];
			return count(n ?? 0, one, many);
		})
		.join(" · ");
}

function Usage({ usage }: { usage: ModelUsage }) {
	const hottest = usage.types.find((t) => t.signal === "hot");
	const crossed = usage.stitches.find((s) => s.runs > 0);
	return (
		<>
			<MetricGrid columns={5}>
				<MetricTile
					label="Queries"
					value={usage.runs.toLocaleString()}
					caption={`in ${usage.days} days that read ${usage.model}`}
				/>
				<MetricTile
					label="Callers"
					value={usage.callers.toLocaleString()}
					caption={kindsText(usage.caller_kinds) || "none"}
				/>
				<MetricTile
					label="Hot types"
					value={usage.hot.length}
					tone="info"
					caption={
						hottest
							? `${hottest.name}, in ${percent(hottest.share)} of queries`
							: "none"
					}
				/>
				<MetricTile
					label="Unused types"
					value={usage.unused.length}
					tone={usage.unused.length ? "warning" : undefined}
					caption={
						usage.unused.length
							? `${usage.unused.join(", ")}, never read in ${usage.days} days`
							: "none"
					}
				/>
				<MetricTile
					label="Stitches"
					value={`${usage.stitches_crossed} of ${usage.stitches_total}`}
					caption={
						crossed
							? `crossed; ${crossed.name ?? crossed.to_type} most`
							: "crossed"
					}
				/>
			</MetricGrid>

			<Section title="Each type">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Type</TableHead>
							<TableHead>Queries</TableHead>
							<TableHead>Share</TableHead>
							<TableHead>By caller</TableHead>
							<TableHead>Last touched</TableHead>
							<TableHead>Signal</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{usage.types.map((t) => (
							<TableRow key={t.key}>
								<TableCell className="font-semibold">{t.name}</TableCell>
								<TableCell>{t.runs.toLocaleString()}</TableCell>
								<TableCell>{percent(t.share)}</TableCell>
								<TableCell>{callersText(t.callers)}</TableCell>
								<TableCell>{when(t.last_at)}</TableCell>
								<TableCell>
									<SignalBadge signal={t.signal} />
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			</Section>

			<Section title="Properties">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Property</TableHead>
							<TableHead>Queries</TableHead>
							<TableHead>Share</TableHead>
							<TableHead>Last touched</TableHead>
							<TableHead>Signal</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{usage.properties.map((p) => (
							<TableRow key={`${p.type_key}:${p.property}`}>
								<TableCell className="font-semibold">
									{p.type}.{p.property}
								</TableCell>
								<TableCell>{p.runs.toLocaleString()}</TableCell>
								<TableCell>{percent(p.share)}</TableCell>
								<TableCell>{when(p.last_at)}</TableCell>
								<TableCell>
									<SignalBadge signal={p.signal} />
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			</Section>

			{usage.stitches.length > 0 && (
				<Section title="Stitches crossed">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Stitch</TableHead>
								<TableHead>Kind</TableHead>
								<TableHead>Queries</TableHead>
								<TableHead>Last crossed</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{usage.stitches.map((s) => (
								<TableRow key={s.id}>
									<TableCell className="font-semibold">
										{s.kind === "anchor"
											? `${s.from_model}.${s.from_type} ≡ ${s.to_model}.${s.to_type}`
											: `${s.from_type} ${s.name ?? ""} → ${s.to_type}`}
									</TableCell>
									<TableCell>{s.kind}</TableCell>
									<TableCell>{s.runs.toLocaleString()}</TableCell>
									<TableCell>{when(s.last_at)}</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</Section>
			)}

			<span className="text-muted-foreground text-sm">
				Counted by the engine from every query in {usage.days} days.
				{usage.signals
					? ""
					: ` The graph has ${count(usage.graph_runs, "query", "queries")}; under 50, nothing is called hot, cold or unused.`}
			</span>
		</>
	);
}

export function UsagePage() {
	const { graph = "" } = useParams();
	const navigate = useNavigate();
	const scope = useHealthScope(graph);
	const usage = useModelUsage(graph, scope.model, scope.days);

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Usage"
				lead="Is each type, property and stitch read, and by whom. Counted by the engine from the query log."
				actions={<HealthPickers scope={scope} />}
			/>
			{!scope.model ? (
				<EmptyState
					title="No models yet"
					description="Usage counts a model's queries."
				/>
			) : usage.isPending ? (
				<Loading />
			) : usage.isError ? (
				<ErrorAlert error={usage.error} onRetry={() => void usage.refetch()} />
			) : usage.data.runs === 0 ? (
				<EmptyState
					title={`No queries in ${usage.data.days} days`}
					description={`Usage counts every plan run in a World. Run one in Explore and ${usage.data.model}'s types, properties and stitches show here.`}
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
				<Usage usage={usage.data} />
			)}
		</div>
	);
}
