/**
 * A type's History tab: every edit to it across the model's versions, newest
 * first, by lineage key so a rename keeps its history. Each row names its
 * version (a draft says so), when it was made, who made it, what changed and
 * what it was and became. The engine returns the rows; this words them.
 */
import {
	Badge,
	EmptyState,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { ErrorAlert, Loading } from "@/app/states";
import { when } from "./Health";
import { describeChange, Who } from "./history";
import { useTypeHistory } from "./queries";

export function TypeHistory({
	graph,
	model,
	typeKey,
}: {
	graph: string;
	model: string;
	typeKey: string;
}) {
	const history = useTypeHistory(graph, model, typeKey);
	if (history.isPending) return <Loading />;
	if (history.isError)
		return (
			<ErrorAlert
				error={history.error}
				onRetry={() => void history.refetch()}
			/>
		);
	if (history.data.length === 0)
		return (
			<EmptyState
				title="No edits recorded"
				description="Edits made to this type in a draft show here, with who made them."
			/>
		);
	return (
		<>
			<div className="overflow-x-auto border">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Version</TableHead>
							<TableHead>When</TableHead>
							<TableHead>Who</TableHead>
							<TableHead>Change</TableHead>
							<TableHead>Was</TableHead>
							<TableHead>Became</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{history.data.map((c) => {
							const words = describeChange(c);
							return (
								<TableRow key={c.id}>
									<TableCell>
										<Badge
											tone={c.version_state === "draft" ? "warning" : "success"}
										>
											v{c.version}
											{c.version_state === "draft" ? " draft" : ""}
										</Badge>
									</TableCell>
									<TableCell className="text-muted-foreground text-sm">
										{when(c.created_at)}
										{c.published_at &&
											` · v${c.version} published ${when(c.published_at)}`}
									</TableCell>
									<TableCell>
										<Who
											name={c.actor}
											apiKey={c.actor_kind === "api_key"}
											assistant={c.proposal_id != null}
										/>
									</TableCell>
									<TableCell>{words.what}</TableCell>
									<TableCell className="text-muted-foreground">
										{words.was}
									</TableCell>
									<TableCell>{words.became}</TableCell>
								</TableRow>
							);
						})}
					</TableBody>
				</Table>
			</div>
			<p className="text-muted-foreground text-sm">
				Every edit to this type across its versions, by lineage key, so a rename
				keeps its history. A status or a tag is a draft change, published like
				any other.
			</p>
		</>
	);
}
