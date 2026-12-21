/**
 * Drift: where the models and the database disagree, from the engine's
 * `drift()`, in tabs by where each finding is (All · In the database only · In
 * the model only · Indexes and constraints). Opening it runs a check; the page
 * around it reads again. A composing app may add actions over the findings and
 * to each finding (`web/schema`); Invana adds none. Given a model, only its
 * findings are listed; without one, every finding in the Graph.
 *
 * | Export | Does |
 * |---|---|
 * | `KIND` | a finding's kind in words, with its tone (the Database tree's meta) |
 * | `WHERE` | the group a finding's kind falls in, as the tree and the tabs name it |
 * | `Drift` | the tabs and the findings' table |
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
	Tabs,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import { useState } from "react";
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

export const WHERE: Record<Finding["kind"], string> = {
	"label.undeclared": "In the database only",
	"type.undeclared": "In the database only",
	"key.undeclared": "In the database only",
	"label.missing": "In the model only",
	"type.missing": "In the model only",
	"key.unseen": "In the model only",
	"index.missing": "Indexes and constraints",
	"index.undeclared": "Indexes and constraints",
	"range.unfit": "Ranges",
};

/** The tabs after All drift; a Range finding shows under All drift only. */
const TABS = [
	"In the database only",
	"In the model only",
	"Indexes and constraints",
] as const;

/** A finding's Drift badge: which side holds it, or what it is about. */
function badge(f: Finding): {
	text: string;
	tone: "warning" | "info" | "muted";
} {
	switch (WHERE[f.kind]) {
		case "In the database only":
			return { text: "database only", tone: "warning" };
		case "In the model only":
			return { text: "model only", tone: "info" };
		case "Ranges":
			return { text: "range", tone: "info" };
		default:
			return {
				text: f.index?.kind === "unique" ? "constraint" : "index",
				tone: f.kind === "index.missing" ? "warning" : "muted",
			};
	}
}

export function Drift({ graph, model }: { graph: string; model?: string }) {
	const drift = useDrift(graph);
	const [tab, setTab] = useState("all");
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
	// The rows each tab lists, counted as the Database tree counts its groups.
	const shown = findings.filter((f) => tab === "all" || WHERE[f.kind] === tab);
	const rows = (group: string) =>
		findings.filter((f) => WHERE[f.kind] === group).length;

	if (findings.length === 0)
		return (
			<EmptyState
				title="In step"
				description="The models and the database agree."
			/>
		);

	return (
		<div className="flex flex-col gap-3">
			<div className="flex flex-wrap items-center gap-2">
				<Tabs variant="underline" value={tab} onValueChange={setTab}>
					<TabsList>
						<TabsTrigger value="all">
							All drift · {findings.length.toLocaleString()}
						</TabsTrigger>
						{TABS.map((g) => (
							<TabsTrigger key={g} value={g}>
								{g} · {rows(g).toLocaleString()}
							</TabsTrigger>
						))}
					</TabsList>
				</Tabs>
				<span className="flex-1" />
				{DriftActions && (
					<DriftActions graph={graph} model={model} findings={shown} />
				)}
			</div>
			{shown.length === 0 ? (
				<p className="text-muted-foreground">Nothing {tab.toLowerCase()}.</p>
			) : (
				<div className="rounded-control border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>What</TableHead>
								<TableHead>Drift</TableHead>
								<TableHead>Found</TableHead>
								{FindingAction && <TableHead>Next step</TableHead>}
							</TableRow>
						</TableHeader>
						<TableBody>
							{shown.map((f) => {
								const b = badge(f);
								return (
									<TableRow key={`${f.kind}:${f.model ?? ""}:${f.where}`}>
										<TableCell>
											<span className="flex items-baseline gap-2">
												<span className="font-mono">{f.where}</span>
												{model === undefined && f.model && (
													<span className="text-muted-foreground">
														{f.model}
													</span>
												)}
											</span>
										</TableCell>
										<TableCell>
											<Badge variant="soft" size="xs" tone={b.tone}>
												{b.text}
											</Badge>
										</TableCell>
										<TableCell className="text-muted-foreground">
											{f.message}
										</TableCell>
										{FindingAction && (
											<TableCell>
												<FindingAction graph={graph} finding={f} />
											</TableCell>
										)}
									</TableRow>
								);
							})}
						</TableBody>
					</Table>
				</div>
			)}
		</div>
	);
}
