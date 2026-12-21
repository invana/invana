/**
 * The Graph's Database page: the active models against what the Graph holds
 * in its database, every model's drift in tabs. **Read again** reads the
 * database again.
 */
import { Button } from "@invana/ui";
import { History } from "lucide-react";
import { useParams } from "react-router";
import { clock, whenLower } from "@/app/ago";
import { PageTitle } from "@/app/PageTitle";
import { useConnectorTitle } from "@/connections/queries";
import { Drift } from "./Drift";
import { useDrift, useGraph } from "./queries";

/** `at 10:02 today`, `at 17:12 yesterday`, else `on Mon 16:20` or `on 12 Nov 2026`. */
function readAt(iso: string): string {
	const text = whenLower(iso);
	const day = text.split(" ")[0];
	return day === "today" || day === "yesterday"
		? `at ${clock(iso)} ${day}`
		: `on ${text}`;
}

export function DatabasePage() {
	const { graph = "" } = useParams();
	const info = useGraph(graph).data;
	const titleOf = useConnectorTitle();
	// The same query Drift lists: one read, shared.
	const drift = useDrift(graph);
	const db = info ? titleOf(info.connection_kind) : "its database";
	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Database"
				lead={[
					`The active models against what ${graph} holds in ${db}.`,
					...(drift.data ? [`Read ${readAt(drift.data.checked_at)}.`] : []),
				].join(" ")}
				actions={
					<Button
						variant="outline"
						size="sm"
						onClick={() => void drift.refetch()}
						disabled={drift.isFetching}
					>
						<History /> Read again
					</Button>
				}
			/>
			<Drift graph={graph} />
			<span className="text-muted-foreground text-sm">
				A fix is made in the model's draft.
			</span>
		</div>
	);
}
