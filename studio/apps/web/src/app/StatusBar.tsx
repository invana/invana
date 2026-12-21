/**
 * The open Graph at the foot of the window and in the header, every number the engine's.
 *
 * | Part | Shows |
 * |---|---|
 * | `StatusBar` | the Graph, its database and health, what its models hold, drafts open; "No Graph open" outside a Graph |
 * | `RunningButton` | loads running now, opening Loads; nothing while none runs |
 * | `PageStatusProvider` · `usePageStatus` | a page's own line, in place of the Graph's counts and drafts: what the page shows and a draft's state |
 */
import { useTheme } from "@invana/themes";
import { AppStatusBar, Button, StatusDot } from "@invana/ui";
import { useQuery } from "@tanstack/react-query";
import {
	createContext,
	type ReactNode,
	useContext,
	useEffect,
	useState,
} from "react";
import { useNavigate } from "react-router";
import { api } from "@/app/session";
import { useLoadCounts } from "@/graphdata/queries";
import { modelPaths } from "@/model/paths";
import { useGraph } from "@/model/queries";
import { useSetup } from "./placeQueries";

const plural = (n: number, one: string, many = `${one}s`) =>
	`${n.toLocaleString()} ${n === 1 ? one : many}`;

/** A page's own line in the status bar: what it shows (`AirRoutes · 3 node · 3 edge types`) and a draft's state. */
export interface PageStatus {
	shows: string;
	/** A draft's state: `v2 draft · 3 staged · valid`. */
	draft?: string;
	/** The draft's tone: issues are `destructive`, a clean check `success`, the rest staged (`warning`). */
	tone?: "warning" | "destructive" | "success";
}

const PageStatusLine = createContext<PageStatus | null>(null);
const SetPageStatus = createContext<(line: PageStatus | null) => void>(
	() => {},
);

/** Holds the open page's status line for the bar; the Shell wraps its frame in it. */
export function PageStatusProvider({ children }: { children: ReactNode }) {
	const [line, setLine] = useState<PageStatus | null>(null);
	return (
		<SetPageStatus.Provider value={setLine}>
			<PageStatusLine.Provider value={line}>{children}</PageStatusLine.Provider>
		</SetPageStatus.Provider>
	);
}

/** Put the page's own line in the status bar while it is open; `shows` null leaves the Graph's counts. */
export function usePageStatus(
	shows: string | null,
	draft?: string,
	tone?: PageStatus["tone"],
) {
	const set = useContext(SetPageStatus);
	useEffect(() => {
		set(shows === null ? null : { shows, draft, tone });
		return () => set(null);
	}, [set, shows, draft, tone]);
}

/** The bar at the right end: what the engine and Studio run, one `v<version>` when they match. */
function useVersion(): string | null {
	const engine = useQuery({
		queryKey: ["health"],
		queryFn: async () => (await api.GET("/health")).data?.version ?? null,
		staleTime: Number.POSITIVE_INFINITY,
	}).data;
	if (!engine) return null;
	const studio = __STUDIO_VERSION__;
	return engine === studio
		? `v${engine}`
		: `Engine ${engine} · Studio ${studio}`;
}

/** The theme's name at the right end, read-only: the choice lives in Settings. */
function ThemeName() {
	const { isDark } = useTheme();
	return isDark ? "Dark" : "Light";
}

/** The bar's right end, the same in or out of a Graph. */
function endOf(running: number, version: string | null) {
	return {
		running,
		theme: <ThemeName />,
		end: version ?? undefined,
	};
}

/** The bar outside a Graph: it says so, with no state dot; on first run the middle reads "Setup n of 4". */
function NoGraphBar() {
	const setup = useSetup().data;
	const version = useVersion();
	return (
		<AppStatusBar
			aria-label="Status"
			className="w-full border-t-0 px-1"
			{...endOf(0, version)}
		>
			{setup && setup.done < setup.total
				? `No Graph open · Setup ${setup.done} of ${setup.total}`
				: "No Graph open"}
		</AppStatusBar>
	);
}

/**
 * The whole bar, end to end: the footer's centre slot holds it alone, and its right end
 * (loads running, theme, version) is drawn by the kit's own props.
 */
export function StatusBar({ graph }: { graph?: string }) {
	return graph ? <GraphBar graph={graph} /> : <NoGraphBar />;
}

/** The Graph's last check as the bar says it: its words and the dot's tone. */
function healthOf(check: { ok: boolean } | null | undefined): {
	label: string;
	tone: "active" | "error" | "draft";
} {
	if (!check) return { label: "not checked", tone: "draft" };
	return check.ok
		? { label: "healthy", tone: "active" }
		: { label: "unreachable", tone: "error" };
}

/** A draft's flag, from the tone its page set: issues are an error, a clean check is valid, the rest is staged. */
function flagOf(page: PageStatus): "success" | "warning" | "error" {
	if (page.tone === "destructive") return "error";
	return page.tone === "success" ? "success" : "warning";
}

function GraphBar({ graph }: { graph: string }) {
	const info = useGraph(graph).data;
	const page = useContext(PageStatusLine);
	const running = useLoadCounts(graph).data?.by_state.running ?? 0;
	const version = useVersion();
	if (!info) return null;

	const database = info.connector_title ?? info.connection_kind;
	const health = healthOf(info.last_check);
	const held = [
		plural(info.models, "model"),
		`${info.node_types.toLocaleString()} node`,
		plural(info.edge_types, "edge type"),
		plural(info.stitches, "stitch", "stitches"),
	].join(" · ");
	const flag = page?.draft
		? { text: page.draft, tone: flagOf(page) }
		: info.drafts > 0
			? {
					text: `${plural(info.drafts, "draft")} open`,
					tone: "warning" as const,
				}
			: null;
	return (
		<AppStatusBar
			aria-label="Status"
			className="w-full border-t-0 px-1"
			state={`${info.name} · ${database} · ${health.label}`}
			tone={health.tone}
			flag={flag?.text}
			flagTone={flag?.tone}
			{...endOf(running, version)}
		>
			{page ? page.shows : held}
		</AppStatusBar>
	);
}

export function RunningButton({ graph }: { graph: string }) {
	const navigate = useNavigate();
	const running = useLoadCounts(graph).data?.by_state.running ?? 0;
	if (!running) return null;
	return (
		<Button
			variant="ghost"
			size="sm"
			onClick={() => navigate(modelPaths.loads(graph))}
		>
			<StatusDot tone="running" />
			{running} running
		</Button>
	);
}
