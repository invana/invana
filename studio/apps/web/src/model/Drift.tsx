/**
 * Drift: where the models and the database disagree, from the engine's
 * `drift()`. Opening it runs a check (and refreshes the badges); Check again
 * runs another. A composing app may add actions over the findings and to each
 * finding (`web/schema`); Invana adds none. Given a model, only its findings
 * are listed (the model page's Database tab); without one, every finding in
 * the Graph (the Database page).
 */
import {
	Badge,
	Button,
	EmptyState,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { RefreshCw } from "lucide-react";
import { count } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { type Finding, useDrift } from "./queries";
import { useSchemaSlots } from "./SchemaSlots";

export const KIND: Record<
	Finding["kind"],
	{ text: string; tone: "warning" | "muted" }
> = {
	"label.missing": { text: "no nodes", tone: "warning" },
	"label.undeclared": { text: "label in no model", tone: "muted" },
	"type.missing": { text: "no relationships", tone: "warning" },
	"type.undeclared": { text: "type in no model", tone: "muted" },
	"key.unseen": { text: "key not seen", tone: "warning" },
	"key.undeclared": { text: "key not declared", tone: "muted" },
	"range.unfit": { text: "value doesn't fit", tone: "warning" },
	"index.missing": { text: "index missing", tone: "warning" },
	"index.undeclared": { text: "index not declared", tone: "muted" },
};

export function Drift({ graph, model }: { graph: string; model?: string }) {
	const drift = useDrift(graph);
	const { driftActions: DriftActions, findingAction: FindingAction } =
		useSchemaSlots();

	if (drift.isPending) return <Loading />;
	if (drift.isError)
		return (
			<ErrorAlert error={drift.error} onRetry={() => void drift.refetch()} />
		);

	const findings = drift.data.findings.filter(
		(f) => model === undefined || f.model === model,
	);

	return (
		<div className="flex flex-col gap-4">
			<div className="flex flex-wrap items-center gap-2">
				<span className="flex-1 text-muted-foreground text-sm">
					{count(findings.length, "finding")} · checked{" "}
					{new Date(drift.data.checked_at).toLocaleString()}
				</span>
				{DriftActions && (
					<DriftActions graph={graph} model={model} findings={findings} />
				)}
				<Button
					variant="outline"
					size="sm"
					onClick={() => void drift.refetch()}
					disabled={drift.isFetching}
				>
					<RefreshCw /> Check again
				</Button>
			</div>
			{findings.length === 0 ? (
				<EmptyState
					title="In step"
					description="The models and the database agree."
				/>
			) : (
				<div className="rounded-control border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Finding</TableHead>
								{model === undefined && <TableHead>Model</TableHead>}
								<TableHead>Where</TableHead>
								<TableHead>What</TableHead>
								<TableHead />
							</TableRow>
						</TableHeader>
						<TableBody>
							{findings.map((f) => (
								<TableRow key={`${f.kind}:${f.model ?? ""}:${f.where}`}>
									<TableCell className="whitespace-nowrap">
										<Badge tone={KIND[f.kind].tone}>{KIND[f.kind].text}</Badge>
									</TableCell>
									{model === undefined && (
										<TableCell className="text-muted-foreground">
											{f.model ?? "—"}
										</TableCell>
									)}
									<TableCell className="font-semibold">{f.where}</TableCell>
									<TableCell>{f.message}</TableCell>
									<TableCell className="text-right">
										{FindingAction && (
											<FindingAction graph={graph} finding={f} />
										)}
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			)}
		</div>
	);
}
