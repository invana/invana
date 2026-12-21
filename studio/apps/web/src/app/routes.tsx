/**
 * Every route in Studio, as a map another app may compose with its own before making the router
 * (`createBrowserRouter([...theirs, ...routes])`), or put its own pages inside the shell with `withShellRoutes`.
 * Pages that need a signed-in user sit under `RequireAuth`.
 * Settings is not a route: it is a modal over any page (`settings/route.ts`).
 * A route names its left columns and its crumbs in its `handle` (`ShellHandle`).
 */
import { RequireAuth, SIGN_IN_PATH, SignInPage } from "@invana-studio/auth";
import { Navigate, type RouteObject, useParams } from "react-router";
import { ActivityPage } from "@/access/ActivityPage";
import { CheckPage } from "@/access/CheckPage";
import { EventsPage } from "@/access/EventsPage";
import { NewPolicyPage } from "@/access/NewPolicyPage";
import { useAccessNavVertical } from "@/access/nav";
import { OverviewPage } from "@/access/OverviewPage";
import { PoliciesPage } from "@/access/PoliciesPage";
import { PolicyPage } from "@/access/PolicyPage";
import { AgentPage } from "@/agents/AgentPage";
import { AgentsPage } from "@/agents/AgentsPage";
import { useAgentsNavVertical } from "@/agents/nav";
import { RunPage } from "@/agents/RunPage";
import { RunsPage } from "@/agents/RunsPage";
import { ExplorePage } from "@/explore/ExplorePage";
import { useExploreNavVertical } from "@/explore/nav";
import { explorePaths } from "@/explore/paths";
import { useExploreTreeView } from "@/explore/tree";
import { LoadPage } from "@/graphdata/LoadPage";
import { LoadsPage } from "@/graphdata/LoadsPage";
import { RecordPage } from "@/graphdata/RecordPage";
import { RecordsIndex, RecordsPage } from "@/graphdata/RecordsPage";
import { useLoadsTreeView, useRecordsTreeView } from "@/graphdata/tree";
import { ConformancePage } from "@/model/ConformancePage";
import { DatabasePage } from "@/model/DatabasePage";
import { DraftedPage } from "@/model/DraftedPage";
import { GlobalModelPage } from "@/model/GlobalModelPage";
import { HealthOverviewPage } from "@/model/HealthOverviewPage";
import { HistoryPage } from "@/model/HistoryPage";
import { ModelPage } from "@/model/ModelPage";
import { PerformancePage } from "@/model/PerformancePage";
import { useModelNavVertical, useModelTreeView } from "@/model/shell";
import { TypePage } from "@/model/TypePage";
import { UsagePage } from "@/model/UsagePage";
import { WorldPage } from "@/model/WorldPage";
import { Home } from "./Home";
import { useHomeNavVertical } from "./nav";
import { PasswordGate } from "./PasswordGate";
import { useGraphEntry } from "./placeQueries";
import { Shell, type ShellHandle } from "./Shell";

const model: ShellHandle = {
	navVertical: useModelNavVertical,
	treeView: useModelTreeView,
};
const crumb = (...labels: string[]): ShellHandle => ({ crumb: () => labels });
const records: ShellHandle = {
	navVertical: useModelNavVertical,
	treeView: useRecordsTreeView,
};
const loads: ShellHandle = {
	navVertical: useModelNavVertical,
	treeView: useLoadsTreeView,
};

const explore: ShellHandle = {
	navVertical: useExploreNavVertical,
	treeView: useExploreTreeView,
};

/** A bare `/g/:graph` opens that Graph where its reader last was, or in Explore. */
function GraphIndex() {
	const { graph = "" } = useParams();
	const entry = useGraphEntry(graph);
	if (entry.isPending) return null;
	return <Navigate to={entry.data ?? explorePaths.home(graph)} replace />;
}

/** The pages inside the shell, behind sign-in and the password gate. */
const shellPages: RouteObject[] = [
	{
		index: true,
		element: <Home />,
		handle: {
			navVertical: useHomeNavVertical,
		} satisfies ShellHandle,
	},
	{ path: "model", element: <Navigate to="/" replace /> },
	{
		// Agents is install-wide: the person's own agents and runs, in every Graph.
		path: "agents",
		handle: {
			navVertical: useAgentsNavVertical,
		} satisfies ShellHandle,
		children: [
			{
				index: true,
				handle: crumb("Agents"),
				element: <AgentsPage />,
			},
			{
				path: "runs",
				handle: crumb("Runs"),
				element: <RunsPage />,
			},
			{
				path: "runs/:run",
				handle: {
					crumb: (p) => ["Runs", p.run ?? ""],
				} satisfies ShellHandle,
				element: <RunPage />,
			},
			{
				path: ":agent",
				handle: {
					crumb: (p) => ["Agents", p.agent ?? ""],
				} satisfies ShellHandle,
				element: <AgentPage />,
			},
		],
	},
	{
		// Access is install-wide: the person's own policies, what they let through, and every step.
		path: "access",
		handle: {
			navVertical: useAccessNavVertical,
		} satisfies ShellHandle,
		children: [
			{
				index: true,
				handle: crumb("Overview"),
				element: <OverviewPage />,
			},
			{
				path: "policies",
				handle: crumb("Policies"),
				element: <PoliciesPage />,
			},
			{
				path: "policies/new",
				handle: crumb("Policies", "New policy"),
				element: <NewPolicyPage />,
			},
			{
				path: "policies/:policy",
				handle: {
					// The third crumb is the open tab, which PolicyPage names (`?tab=` is not a param).
					crumb: (p) => ["Policies", p.policy ?? "", `${p.policy}:tab`],
				} satisfies ShellHandle,
				element: <PolicyPage />,
			},
			{
				path: "check",
				handle: crumb("Check access"),
				element: <CheckPage />,
			},
			{
				path: "activity",
				handle: crumb("Activity"),
				element: <ActivityPage />,
			},
			{
				path: "activity/events",
				handle: crumb("Activity", "Events"),
				element: <EventsPage />,
			},
		],
	},
	{ path: "g/:graph", element: <GraphIndex /> },
	{
		// One page for both: the boards stay mounted as tabs while the address names the open one.
		path: "g/:graph/explore",
		handle: explore,
		element: <ExplorePage />,
		children: [
			// The children name the open board for the crumb; ExplorePage draws it, so they render nothing.
			{ index: true, handle: crumb("Explore"), element: null },
			{
				path: "boards/:board",
				element: null,
				// The board's id, shown as its title once Explore has it.
				handle: {
					crumb: (p) => ["Explore", p.board ?? ""],
				} satisfies ShellHandle,
			},
		],
	},
	{
		path: "g/:graph/model",
		handle: model,
		children: [
			{
				index: true,
				handle: crumb("Global model"),
				element: <GlobalModelPage />,
			},
			{
				path: "database",
				handle: crumb("Health", "Database"),
				element: <DatabasePage />,
			},
			{
				path: "health",
				handle: crumb("Health"),
				element: <HealthOverviewPage />,
			},
			{
				path: "conformance",
				handle: crumb("Health", "Conformance"),
				element: <ConformancePage />,
			},
			{
				path: "usage",
				handle: crumb("Health", "Usage"),
				element: <UsagePage />,
			},
			{
				path: "performance",
				handle: crumb("Health", "Performance"),
				element: <PerformancePage />,
			},
			{
				path: "history",
				handle: crumb("History"),
				element: <HistoryPage />,
			},
			{
				path: "models/:model",
				handle: {
					crumb: (p) => ["Models", p.model ?? ""],
				} satisfies ShellHandle,
				element: <ModelPage />,
			},
			{
				path: "models/:model/drafted",
				handle: {
					crumb: (p) => ["Models", p.model ?? "", "Drafted from the data"],
				} satisfies ShellHandle,
				element: <DraftedPage />,
			},
			{
				path: "models/:model/types/:type",
				handle: {
					crumb: (p) => ["Models", p.model ?? "", p.type ?? ""],
				} satisfies ShellHandle,
				element: <TypePage />,
			},
			{
				path: "records",
				handle: records,
				children: [
					{
						index: true,
						handle: crumb("Records"),
						element: <RecordsIndex />,
					},
					{
						path: ":model/:type",
						handle: {
							crumb: (p) => ["Records", p.model ?? "", p.type ?? ""],
						} satisfies ShellHandle,
						element: <RecordsPage />,
					},
					{
						path: ":model/:type/:key",
						handle: {
							crumb: (p) => [
								"Records",
								p.model ?? "",
								p.type ?? "",
								p.key ?? "",
							],
						} satisfies ShellHandle,
						element: <RecordPage />,
					},
				],
			},
			{
				path: "loads",
				handle: loads,
				children: [
					{
						index: true,
						handle: crumb("Loads", "All loads"),
						element: <LoadsPage />,
					},
					{
						path: ":id",
						handle: {
							// LoadPage names the load's id by its source.
							crumb: (p) => ["Loads", p.id ?? ""],
						} satisfies ShellHandle,
						element: <LoadPage />,
					},
				],
			},
			{
				path: "worlds/:world",
				handle: {
					crumb: (p) => ["Worlds", p.world ?? ""],
				} satisfies ShellHandle,
				element: <WorldPage />,
			},
		],
	},
];

/** The route table around `shell`: sign-in, then the gates and the shell, then anything else goes Home. */
const tree = (shell: RouteObject[]): RouteObject[] => [
	{ path: SIGN_IN_PATH, element: <SignInPage /> },
	{
		element: <RequireAuth />,
		children: [
			{
				element: <PasswordGate />,
				children: [{ element: <Shell />, children: shell }],
			},
		],
	},
	{ path: "*", element: <Navigate to="/" replace /> },
];

export const routes: RouteObject[] = tree(shellPages);

/**
 * `routes` with a composing app's `pages` inside the shell, so each gets Studio's frame (the header, the views
 * column with the account, the assistant) behind sign-in and the password gate. A page whose `handle` names no
 * views column gets Home's; a page whose `path` is one of Studio's replaces Studio's.
 *
 * ```tsx
 * createBrowserRouter(withShellRoutes([{ path: "reports", handle: { crumb: () => ["Reports"] }, element: <Reports /> }]));
 * ```
 */
export function withShellRoutes(pages: RouteObject[]): RouteObject[] {
	const taken = new Set(pages.flatMap((page) => page.path ?? []));
	return tree([
		...pages.map((page) => ({
			...page,
			handle: { navVertical: useHomeNavVertical, ...page.handle },
		})),
		...shellPages.filter((page) => !taken.has(page.path ?? "")),
	]);
}
