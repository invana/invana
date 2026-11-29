/**
 * Health › Conformance (GV-5): the nodes whose values break the rules the
 * active versions declare (required, min and max, values, unique), per node
 * type and rule, with when each was checked. The engine counts them after
 * each publish and load and on **Check again**; Studio counts nothing. The
 * tree's `?type=` narrows the page to one type; a rule's row opens that
 * type's Records.
 */

import { dataVar } from "@invana/styling/color";
import {
	Button,
	EmptyState,
	MetricGrid,
	MetricTile,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { ChevronDown, ChevronRight, History, Info } from "lucide-react";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { hueOf } from "./board";
import { when } from "./Health";
import { modelPaths } from "./paths";
import {
	type Conformance,
	useCheckConformance,
	useConformance,
} from "./queries";

type RuleCount = Conformance["counts"][number];

/** `min 3`, `values draft, won`, `required`: a rule as the model declares it. */
const ruleText = (c: RuleCount) => (c.limit ? `${c.rule} ${c.limit}` : c.rule);

function Rules({
	graph,
	rows,
	tone,
}: {
	graph: string;
	rows: RuleCount[];
	tone?: "warning";
}) {
	return (
		<div className="border">
			<Table>
				<TableHeader>
					<TableRow>
						<TableHead>Type</TableHead>
						<TableHead>Rule</TableHead>
						<TableHead>Property</TableHead>
						<TableHead className="text-right">Nodes</TableHead>
						<TableHead>Checked</TableHead>
						<TableHead />
					</TableRow>
				</TableHeader>
				<TableBody>
					{rows.map((c) => (
						<TableRow key={`${c.model}.${c.type}.${c.property}.${c.rule}`}>
							<TableCell>
								<span className="flex items-center gap-2">
									<span
										aria-hidden
										className="size-2 rounded-full"
										style={{ background: dataVar(hueOf(c.model)) }}
									/>
									<b>{c.type}</b>
									<span className="text-muted-foreground">{c.model}</span>
								</span>
							</TableCell>
							<TableCell>{ruleText(c)}</TableCell>
							<TableCell className="font-mono">{c.property}</TableCell>
							<TableCell
								className={`text-right ${tone === "warning" ? "font-semibold text-warning" : ""}`}
							>
								{c.breaking.toLocaleString()}
							</TableCell>
							<TableCell className="text-muted-foreground">
								{when(c.checked_at)}
							</TableCell>
							<TableCell className="text-right">
								<Link to={modelPaths.records(graph, c.model, c.type)}>
									Open records
								</Link>
							</TableCell>
						</TableRow>
					))}
				</TableBody>
			</Table>
		</div>
	);
}

export function ConformancePage() {
	const { graph = "" } = useParams();
	const [params] = useSearchParams();
	const type = params.get("type");
	const checked = useConformance(graph);
	const recheck = useCheckConformance(graph);
	const [showInStep, setShowInStep] = useState(false);
	const c = checked.data;
	const mine = (r: RuleCount) => !type || `${r.model}.${r.type}` === type;
	const breaking = c?.counts.filter((r) => r.breaking > 0 && mine(r)) ?? [];
	const inStep = c?.counts.filter((r) => r.breaking === 0 && mine(r)) ?? [];

	const body = () => {
		if (checked.isError)
			return (
				<ErrorAlert
					error={checked.error}
					onRetry={() => void checked.refetch()}
				/>
			);
		if (!c) return <Loading />;
		if (c.checked_at == null)
			return (
				<EmptyState
					title="Not checked yet"
					description="Conformance counts the nodes whose values break the active versions' rules. It runs after each publish and load, or now."
					actions={
						<Button
							size="sm"
							onClick={() => recheck.mutate()}
							disabled={recheck.isPending}
						>
							<History /> Check now
						</Button>
					}
				/>
			);
		return (
			<>
				<MetricGrid columns={4}>
					<MetricTile
						label="Nodes breaking a rule"
						value={(c.breaking ?? 0).toLocaleString()}
						caption={`in ${count(c.breaking_types, "type")}`}
						tone={c.breaking ? "warning" : undefined}
						flagged={!!c.breaking}
					/>
					<MetricTile
						label="Rules checked"
						value={c.rules.toLocaleString()}
						caption={`in ${count(c.types, "node type")}`}
					/>
					<MetricTile
						label="In step"
						value={count(c.in_step, "rule")}
						caption="no node breaks them"
					/>
					<MetricTile label="Checked" value={when(c.checked_at)} />
				</MetricGrid>
				<section className="flex flex-col gap-2">
					<div className="flex items-baseline gap-2">
						<h2 className="font-semibold">Breaking a rule</h2>
						<span className="text-muted-foreground text-sm">
							{type ? `${type} · ` : ""}
							{count(breaking.length, "rule")}
						</span>
					</div>
					{breaking.length ? (
						<Rules graph={graph} rows={breaking} tone="warning" />
					) : (
						<p className="text-muted-foreground">
							No node breaks a rule{type ? ` of ${type}` : ""}.
						</p>
					)}
				</section>
				{inStep.length > 0 && (
					<section className="flex flex-col gap-2">
						<button
							type="button"
							aria-expanded={showInStep}
							onClick={() => setShowInStep((v) => !v)}
							className="flex items-center gap-1.5 self-start font-semibold"
						>
							{showInStep ? (
								<ChevronDown className="size-4" />
							) : (
								<ChevronRight className="size-4" />
							)}
							In step
							<span className="font-normal text-muted-foreground text-sm">
								{count(inStep.length, "rule")}
							</span>
						</button>
						{showInStep && <Rules graph={graph} rows={inStep} />}
					</section>
				)}
				<p className="flex items-center gap-2 border px-3 py-2 text-muted-foreground text-sm">
					<Info className="size-3.5 shrink-0" />
					Conformance counts the nodes whose values break the active versions'
					rules: required, min and max, values, unique. A node breaking two
					rules counts twice. Database compares structure. Checked after each
					publish and load, and on Check again.
				</p>
			</>
		);
	};

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Conformance"
				lead={
					c?.checked_at
						? `${count(c.breaking ?? 0, "node")} break a rule · checked ${when(c.checked_at)}`
						: undefined
				}
				actions={
					c?.checked_at ? (
						<Button
							size="sm"
							variant="outline"
							onClick={() => recheck.mutate()}
							disabled={recheck.isPending}
						>
							<History /> Check again
						</Button>
					) : undefined
				}
			/>
			{recheck.isError && (
				<ErrorAlert error={recheck.error} title="That check didn't run" />
			)}
			{body()}
		</div>
	);
}
