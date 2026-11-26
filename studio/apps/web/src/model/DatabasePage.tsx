/**
 * The Graph's Database page: drift across every model, with Repair and Adopt.
 */
import { useParams } from "react-router";
import { PageTitle } from "@/app/PageTitle";
import { Drift } from "./Drift";

export function DatabasePage() {
	const { graph = "" } = useParams();
	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Database"
				lead={`Where the active models and ${graph}'s database disagree.`}
			/>
			<Drift graph={graph} />
		</div>
	);
}
