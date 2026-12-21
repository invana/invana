/**
 * The header's Graph switcher, right after Invana: every Graph the caller may use, with its database and the place
 * last used in it (Home's `graphs`); "All Graphs" or "Choose a Graph" with none open; All Graphs · New Graph… (the
 * `?new-graph` modal) below. Choosing one opens that Graph where the reader last was, or in Explore. The World is not
 * here: a board switches its own (`explore/toKit.ts`), and a new board's is picked in Explore (`NewBoardWorld`).
 */
import { RichSelect } from "@invana/ui";
import { House, Plus } from "lucide-react";
import { useNavigate, useParams } from "react-router";
import { useConnectorTitle } from "@/connections/queries";
import { useNewGraphRoute } from "@/model/NewGraphDialog";
import { useGraphs } from "@/model/queries";
import { ago } from "./ago";
import { useHome, useOpenGraph } from "./placeQueries";

/** `none` is what the trigger reads with no Graph open. */
export function GraphSwitcher({ none }: { none: string }) {
	const { graph = "" } = useParams();
	const navigate = useNavigate();
	const graphs = useGraphs().data ?? [];
	const been = new Map((useHome().data?.graphs ?? []).map((g) => [g.name, g]));
	const newGraph = useNewGraphRoute();
	const open = useOpenGraph();
	/** The connector's title ("Neo4j") for a connection kind ("neo4j"); the kind when it is unknown. */
	const titleOf = useConnectorTitle();
	const kinds = new Map(
		graphs.map((g) => [g.name, titleOf(g.connection_kind)]),
	);
	return (
		<span className="flex items-center gap-1 text-base font-normal">
			<RichSelect
				appearance="inline"
				chevron="up-down"
				label="Graph"
				triggerAriaLabel="Graph"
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
						<span className="text-muted-foreground">{none}</span>
					)
				}
				options={graphs.map((g) => {
					const last = been.get(g.name);
					return {
						value: g.name,
						label: g.name,
						description: last ? (
							<>
								{titleOf(g.connection_kind)} · {last.place.label}
								{last.reachable === false && (
									<span className="block text-warning">
										Can’t reach the database
									</span>
								)}
							</>
						) : (
							titleOf(g.connection_kind)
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
					{
						id: "new",
						label: "New Graph…",
						icon: Plus,
						onSelect: newGraph.go,
					},
				]}
			/>
		</span>
	);
}
