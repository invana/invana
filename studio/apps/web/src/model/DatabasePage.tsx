/**
 * The Graph's Database page: drift across every model, with Repair and Adopt.
 */
import { useParams } from "react-router";
import { Drift } from "./Drift";

export function DatabasePage() {
	const { graph = "" } = useParams();
	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<div className="flex flex-col gap-1">
				<h1 className="font-semibold">Database</h1>
				<p className="text-muted-foreground">
					Where the active models and {graph}'s database disagree.
				</p>
			</div>
			<Drift graph={graph} />
		</div>
	);
}
