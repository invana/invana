/**
 * Drift: where the models and the database disagree, from the engine's
 * `drift()`. Opening it runs a check (and refreshes the badges); Check again
 * runs another. A modeller or an admin repairs a model's missing indexes and
 * constraints; an admin adopts one the database holds into the model's draft. Given a model, only
 * its findings are listed (the model page's Database tab); without one, every
 * finding in the Graph (the Database page).
 */
import {
	Badge,
	Button,
	EmptyState,
	Spinner,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useRole } from "@invana-studio/auth";
import { RefreshCw } from "lucide-react";
import { type Finding, useAdopt, useDrift, useRepair } from "./queries";

const KIND: Record<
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
	const { isAdmin: admin, canModel } = useRole();
	const drift = useDrift(graph, canModel);
	const repair = useRepair(graph);
	const adopt = useAdopt(graph);

	if (!canModel)
		return (
			<p className="text-muted-foreground text-sm">
				Modellers and Admins check the database against the models.
			</p>
		);

	if (drift.isPending)
		return (
			<div className="flex justify-center p-6">
				<Spinner />
			</div>
		);
	if (drift.isError)
		return (
			<p role="alert" className="text-destructive text-sm">
				{problemMessage(drift.error)}
			</p>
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
					{findings.length} finding{findings.length === 1 ? "" : "s"} · checked{" "}
					{new Date(drift.data.checked_at).toLocaleString()}
				</span>
				{canModel &&
					[...missing].map(([name, count]) => (
						<Button
							key={name}
							size="sm"
							onClick={() => repair.mutate(name)}
							disabled={repair.isPending}
						>
							Repair {name} · {count}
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
			{failure && (
				<p role="alert" className="text-destructive text-sm">
					{problemMessage(failure)}
				</p>
			)}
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
										{admin &&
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
