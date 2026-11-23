/**
 * The Graph's Stitches page: every stitch between its models, and the anchors
 * the data suggests.
 */
import { useParams } from "react-router";
import { Stitches } from "./Stitches";

export function StitchesPage() {
	const { graph = "" } = useParams();
	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<div className="flex flex-col gap-1">
				<h1 className="font-semibold">Stitches</h1>
				<p className="text-muted-foreground">
					Links between the models of {graph}: anchors say two types are the
					same thing; relationships join them with an edge type.
				</p>
			</div>
			<Stitches graph={graph} />
		</div>
	);
}
