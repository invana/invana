/**
 * The open Graph at the foot of the window and in the header, every number the engine's.
 *
 * | Part | Shows |
 * |---|---|
 * | `StatusBar` | the Graph and its database, what its models hold, drafts open; "No Graph open" outside a Graph |
 * | `StatusBarEnd` | its right end: loads running, the theme, the version (both, when the engine's and Studio's differ) |
 * | `RunningButton` | loads running now, opening Loads; nothing while none runs |
 */
import { useTheme } from "@invana/themes";
import { AppStatusBar, Button, StatusDot } from "@invana/ui";
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router";
import { api } from "@/app/session";
import { useLoadCounts } from "@/graphdata/queries";
import { modelPaths } from "@/model/paths";
import { useGraph } from "@/model/queries";

const THEMES = { light: "Light", dark: "Dark", system: "System" } as const;

const plural = (n: number, one: string, many = `${one}s`) =>
	`${n.toLocaleString()} ${n === 1 ? one : many}`;

/** The bar outside a Graph: it says so, with no state dot. */
function NoGraphBar() {
	return (
		<AppStatusBar aria-label="Status" className="border-t-0 px-1">
			No Graph open
		</AppStatusBar>
	);
}

export function StatusBar({ graph }: { graph?: string }) {
	return graph ? <GraphBar graph={graph} /> : <NoGraphBar />;
}

function GraphBar({ graph }: { graph: string }) {
	const info = useGraph(graph).data;
	if (!info) return null;

	const held = [
		plural(info.models, "model"),
		plural(info.node_types, "node type"),
		plural(info.edge_types, "edge type"),
		plural(info.stitches, "stitch", "stitches"),
	].join(" · ");
	return (
		<AppStatusBar
			aria-label="Status"
			className="border-t-0 px-1"
			state={`${info.name} · ${info.connection_kind}`}
			tone="active"
		>
			<span className="flex items-center gap-4">
				<span>{held}</span>
				{info.drafts > 0 && (
					<span className="flex items-center gap-1.5 text-warning">
						<StatusDot tone="warning" />
						{plural(info.drafts, "draft")} open
					</span>
				)}
			</span>
		</AppStatusBar>
	);
}

/** The status bar's right end: loads running inside a Graph, and the theme. */
export function StatusBarEnd({ graph }: { graph?: string }) {
	return graph ? <EndInGraph graph={graph} /> : <End running={0} />;
}

function EndInGraph({ graph }: { graph: string }) {
	const running = useLoadCounts(graph).data?.by_state.running ?? 0;
	return <End running={running} />;
}

function End({ running }: { running: number }) {
	const { mode } = useTheme();
	return (
		<span className="flex items-center gap-4 px-2 text-sm text-muted-foreground">
			{running > 0 && (
				<span className="flex items-center gap-1.5">
					<StatusDot tone="running" />
					{running} running
				</span>
			)}
			<span className="border-l border-border pl-3">{THEMES[mode]}</span>
			<Version />
		</span>
	);
}

/** One version when the engine and Studio match, both when they differ; nothing until the engine answers. */
function Version() {
	const engine = useQuery({
		queryKey: ["health"],
		queryFn: async () => (await api.GET("/health")).data?.version ?? null,
		staleTime: Number.POSITIVE_INFINITY,
	}).data;
	if (!engine) return null;
	const studio = __STUDIO_VERSION__;
	return (
		<span
			className="border-l border-border pl-3"
			title={`Engine ${engine} · Studio ${studio}`}
		>
			{engine === studio ? `v${engine}` : `Engine ${engine} · Studio ${studio}`}
		</span>
	);
}

export function RunningButton({ graph }: { graph: string }) {
	const navigate = useNavigate();
	const running = useLoadCounts(graph).data?.by_state.running ?? 0;
	if (!running) return null;
	return (
		<Button
			variant="outline"
			size="sm"
			onClick={() => navigate(modelPaths.loads(graph))}
		>
			<StatusDot tone="running" />
			{running} running
		</Button>
	);
}
