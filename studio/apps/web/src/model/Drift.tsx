/**
 * Drift: where the models and the database disagree, from the engine's
 * `drift()`. Opening it runs a check (and refreshes the badges); Check again
 * runs another. A modeller or an admin repairs a model's missing indexes and
 * constraints, or adopts one the database holds into the model's draft. Given a model, only
 * its findings are listed (the model page's Database tab); without one, every
 * finding in the Graph (the Database page).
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
import { useRole } from "@invana-studio/auth";
import { RefreshCw } from "lucide-react";
import { count } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { type Finding, useAdopt, useDrift, useRepair } from "./queries";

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
	const { canModel } = useRole();
	const drift = useDrift(graph, canModel);
	const repair = useRepair(graph);
	const adopt = useAdopt(graph);

	if (!canModel)
		return (
			<p className="text-muted-foreground text-sm">
				Modellers and Admins check the database against the models.
			</p>
		);

	if (drift.isPending) return <Loading />;
	if (drift.isError)
		return (
			<ErrorAlert error={drift.error} onRetry={() => void drift.refetch()} />
		);

	const findings = drift.data.findings.filter(
		(f) => model === undefined || f.model === model,
	);
	const missing = new Map<string, number>();
	for (const f of findings)
		if (f.kind === "index.missing" && f.model)
			missing.set(f.model, (missing.get(f.model) ?? 0) + 1);
	const failure = repair.error ?? adopt.error;

	return (
		<div className="flex flex-col gap-4">
			<div className="flex flex-wrap items-center gap-2">
				<span className="flex-1 text-muted-foreground text-sm">
					{count(findings.length, "finding")} · checked{" "}
					{new Date(drift.data.checked_at).toLocaleString()}
				</span>
				{canModel &&
					[...missing].map(([name, n]) => (
						<Button
							key={name}
							size="sm"
							onClick={() => repair.mutate(name)}
							disabled={repair.isPending}
						>
							Repair {name} · {n}
						</Button>
					))}
				<Button
					variant="outline"
					size="sm"
					onClick={() => void drift.refetch()}
					disabled={drift.isFetching}
				>
					<RefreshCw /> Check again
				</Button>
			</div>
			{failure && <ErrorAlert error={failure} title="That didn't work" />}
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
								<TableRow key={`${f.kind}:${f.where}`}>
									<TableCell>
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
										{canModel &&
											f.kind === "index.undeclared" &&
											f.model &&
											f.index && (
												<Button
													variant="outline"
													size="xs"
													disabled={adopt.isPending}
													onClick={() =>
														adopt.mutate({
															model: f.model as string,
															index: f.index as NonNullable<Finding["index"]>,
														})
													}
												>
													Adopt
												</Button>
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
