/**
 * The header's Graph and World pickers, after the product menu on every page.
 *
 * | Picker | Shows | Choosing |
 * |---|---|---|
 * | Graph | every Graph the caller may use, with its database and the place last used in it (Home's `graphs`); "No Graph" on Home; All Graphs · New Graph… (admins; the `?new-graph` modal) below | opens that Graph where the reader last was, or in Explore |
 * | World | the Worlds the caller may use in the open Graph; hidden outside a Graph | sets the page's `?world=` |
 */
import { RichSelect } from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import { Compass, Database, House, Plus } from "lucide-react";
import { useLocation, useNavigate, useParams } from "react-router";
import { DEFAULT_WORLD, useExploreWorld } from "@/explore/world";
import { useNewGraphRoute } from "@/model/NewGraphDialog";
import { useGraphs } from "@/model/queries";
import { ago } from "./ago";
import { useHome, useOpenGraph } from "./placeQueries";

const NONE = "";

function WorldPicker({ graph }: { graph: string }) {
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const { world, usable } = useExploreWorld(graph);
	if (!usable.length) return null;
	return (
		<RichSelect
			appearance="inline"
			label="World"
			triggerAriaLabel="World"
			triggerIcon={Compass}
			value={world ?? NONE}
			placeholder="No World"
			triggerClassName="h-control-sm font-semibold"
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
	const navigate = useNavigate();
	const graphs = useGraphs().data ?? [];
	const been = new Map((useHome().data?.graphs ?? []).map((g) => [g.name, g]));
	const { canModel } = useRole();
	const newGraph = useNewGraphRoute();
	const open = useOpenGraph();
	const kinds = new Map(graphs.map((g) => [g.name, g.connection_kind]));
	return (
		<span className="flex items-center gap-1 text-base font-normal">
			<RichSelect
				appearance="inline"
				label="Graph"
				triggerAriaLabel="Graph"
				triggerIcon={Database}
				triggerClassName="h-control-sm"
				value={graph}
				renderValue={([picked]) =>
					picked ? (
						<>
							<span className="font-semibold">{picked.label}</span>
							<span className="text-muted-foreground text-sm">
								{kinds.get(graph)}
							</span>
						</>
					) : (
						<span className="font-semibold text-warning">No Graph</span>
					)
				}
				options={graphs.map((g) => {
					const last = been.get(g.name);
					return {
						value: g.name,
						label: g.name,
						description: last ? (
							<>
								{g.connection_kind} · {last.place.label}
								{last.reachable === false && (
									<span className="block text-warning">
										Can’t reach the database
									</span>
								)}
							</>
						) : (
							g.connection_kind
						),
						badge: last && ago(last.place.visited_at),
					};
				})}
				onChange={(next) => void open(next as string)}
				actions={[
					{
						id: "home",
						label: "All Graphs on Home",
						icon: House,
						onSelect: () => navigate("/"),
					},
					...(canModel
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
