/**
 * The frame around every signed-in page, on `AppLayoutV2`: the header (the
 * product menu and the breadcrumb, the user menu), the two left columns when
 * the open route names them, the page, and Settings over it.
 *
 * A route names its left columns and its place in the breadcrumb through its
 * `handle`; each column is a hook named for the kit component it feeds:
 *
 *     {
 *       path: "/g/:graph/model",
 *       handle: { navVertical: useModelNavVertical, treeView: useModelTreeView },
 *       children: [{ path: "guardrails", handle: { crumb: () => ["Guardrails"] }, … }],
 *     }
 *
 * The views column folds to its icon rail and takes the tree column with it;
 * ⌘B (Ctrl+B) flips it, and the choice is kept for the next visit.
 */
import { AppLayoutV2 } from "@invana/themes";
import {
	HeaderTrail,
	type HeaderTrailCrumb,
	type NavVerticalProps,
	ProductMenu,
	TreeView,
	type TreeViewProps,
} from "@invana/ui";
import { Hexagon, House, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
	Outlet,
	type Params,
	useLocation,
	useMatches,
	useNavigate,
	useParams,
} from "react-router";
import { SettingsModal } from "@/settings/SettingsModal";
import { UserMenu } from "./UserMenu";

/** What a route may put in the shell. */
export interface ShellHandle {
	/** The views column, as `NavVertical` props. */
	navVertical?: () => NavVerticalProps;
	/** The tree column, as `TreeView` props. */
	treeView?: () => TreeViewProps;
	/** This route's crumbs after the product, read off its params. */
	crumb?: (params: Params) => string[];
}

const EXPANDED_KEY = "invana.shell.expanded";

/** Whether the views column is open; kept per browser, open when nothing is stored. */
function useExpanded(): [boolean, (next: boolean) => void] {
	const [expanded, setState] = useState(() => {
		try {
			return localStorage.getItem(EXPANDED_KEY) !== "false";
		} catch {
			return true;
		}
	});
	const set = useCallback((next: boolean) => {
		setState(next);
		try {
			localStorage.setItem(EXPANDED_KEY, String(next));
		} catch {
			// A private window keeps it for this visit only.
		}
	}, []);
	useEffect(() => {
		const onKey = (e: KeyboardEvent) => {
			if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "b") {
				e.preventDefault();
				setState((now) => {
					try {
						localStorage.setItem(EXPANDED_KEY, String(!now));
					} catch {
						// As above.
					}
					return !now;
				});
			}
		};
		window.addEventListener("keydown", onKey);
		return () => window.removeEventListener("keydown", onKey);
	}, []);
	return [expanded, set];
}

/** The product menu: Home, and Model on the open graph or the graph list. */
function useProducts() {
	const { pathname } = useLocation();
	const { graph } = useParams();
	const navigate = useNavigate();
	const inModel = pathname === "/model" || /^\/g\/[^/]+\/model/.test(pathname);
	return [
		{
			label: "Invana",
			items: [
				{
					key: "home",
					name: "Home",
					description: "Where to start",
					icon: House,
					current: pathname === "/",
					onSelect: () => navigate("/"),
				},
				{
					key: "model",
					name: "Model",
					description: "Types, stitches, worlds and guardrails",
					icon: Hexagon,
					current: inModel,
					onSelect: () => navigate(graph ? `/g/${graph}/model` : "/model"),
				},
			],
		},
	];
}

const none = () => undefined;

/** The layout for one set of column hooks; remounted when the hooks change, so each keeps its order. */
function Frame({
	useNav,
	useTree,
	crumbs,
}: {
	useNav?: () => NavVerticalProps;
	useTree?: () => TreeViewProps;
	crumbs: HeaderTrailCrumb[];
}) {
	const nav = (useNav ?? none)();
	const tree = (useTree ?? none)();
	const [expanded, setExpanded] = useExpanded();
	const products = useProducts();

	return (
		<AppLayoutV2
			header={{
				className: "!h-10 px-2",
				left: (
					<HeaderTrail
						brand={<ProductMenu title="Invana" groups={products} />}
						crumbs={crumbs}
					/>
				),
				right: <UserMenu />,
			}}
			leftNav={
				nav
					? {
							...nav,
							expanded,
							onExpandedChange: setExpanded,
							toggle: {
								expandIcon: PanelLeftOpen,
								collapseIcon: PanelLeftClose,
								expandLabel: "Expand ⌘B",
								collapseLabel: "Collapse ⌘B",
							},
						}
					: undefined
			}
			leftSection={
				tree && expanded
					? { defaultSize: "280px", content: <TreeView {...tree} /> }
					: undefined
			}
			mainSection={{ content: <Outlet /> }}
		/>
	);
}

export function Shell() {
	const matches = useMatches();
	const handle = (m: (typeof matches)[number]) =>
		m.handle as ShellHandle | undefined;
	// The deepest route that names the columns; its id keys the frame, so the column hooks stay put within it.
	const owner = [...matches]
		.reverse()
		.find((m) => handle(m)?.navVertical || handle(m)?.treeView);
	const useNav = owner && handle(owner)?.navVertical;
	const useTree = owner && handle(owner)?.treeView;
	const crumbs = matches.flatMap((m) =>
		(handle(m)?.crumb?.(m.params) ?? []).map((label) => ({ label })),
	);
	return (
		<>
			<Frame
				key={owner?.id ?? "none"}
				useNav={useNav}
				useTree={useTree}
				crumbs={crumbs}
			/>
			<SettingsModal />
		</>
	);
}
