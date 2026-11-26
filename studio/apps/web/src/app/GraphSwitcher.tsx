/**
 * The header's Graph and World pickers, after the product menu on every page.
 *
 * | Picker | Shows | Choosing |
 * |---|---|---|
 * | Graph | every Graph the caller may use, with its database; "No Graph" on Home; All Graphs · New Graph… (admins; the `?new-graph` modal) below | opens that Graph in the product the reader is in (Explore from Home) |
 * | World | the Worlds the caller may use in the open Graph; hidden outside a Graph | sets the page's `?world=` |
 */
import { RichSelect } from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import { Compass, Hexagon, House, Plus } from "lucide-react";
import { useLocation, useNavigate, useParams } from "react-router";
import { explorePaths } from "@/explore/paths";
import { DEFAULT_WORLD, useExploreWorld } from "@/explore/world";
import { useNewGraphRoute } from "@/model/NewGraphDialog";
import { modelPaths } from "@/model/paths";
import { useGraphs } from "@/model/queries";

const NONE = "";

function WorldPicker({ graph }: { graph: string }) {
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const { world, usable } = useExploreWorld(graph);
	return (
		<RichSelect
			appearance="inline"
			label="World"
			triggerAriaLabel="World"
			triggerIcon={Compass}
			value={world ?? NONE}
			placeholder="No World"
			disabled={!usable.length}
			options={usable.map((w) => ({
				value: w,
				label: w === DEFAULT_WORLD ? "Default" : w,
			}))}
			onChange={(next) =>
				navigate(`${pathname}?world=${encodeURIComponent(next as string)}`)
			}
		/>
	);
}

export function GraphSwitcher() {
	const { graph = "" } = useParams();
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const graphs = useGraphs().data ?? [];
	const { isAdmin } = useRole();
	const newGraph = useNewGraphRoute();
	const inModel = /^\/g\/[^/]+\/model/.test(pathname);
	const open = (name: string) =>
		navigate(inModel ? modelPaths.global(name) : explorePaths.home(name));
	return (
		<span className="flex items-center gap-1 text-sm font-normal">
			<RichSelect
				appearance="inline"
				label="Graph"
				triggerAriaLabel="Graph"
				triggerIcon={Hexagon}
				value={graph}
				placeholder="No Graph"
				options={graphs.map((g) => ({
					value: g.name,
					label: g.name,
					description: g.connection_kind,
				}))}
				onChange={(next) => open(next as string)}
				actions={[
					{
						id: "home",
						label: "All Graphs on Home",
						icon: House,
						onSelect: () => navigate("/"),
					},
					...(isAdmin
						? [
								{
									id: "new",
									label: "New Graph…",
									icon: Plus,
									onSelect: newGraph.go,
								},
							]
						: []),
				]}
			/>
			{graph && <WorldPicker graph={graph} />}
		</span>
	);
}
