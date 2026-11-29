/**
 * A panel's **Read from**: what answered it, from the run it was recorded as
 * (`GET …/runs/{run_id}`). The model versions it read with who published each
 * and why, the World as it was (the models it saw, what it hid, its window
 * and regions), the guardrails in force, what it read that is deprecated, and
 * the query's shape, every filter value a `?`. All of it the engine's; the log never keeps values, so neither
 * does this.
 */
import {
	Badge,
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@invana/ui";
import type { ReactNode } from "react";
import { Link } from "react-router";
import { ErrorAlert, Loading } from "@/app/states";
import { modelPaths } from "@/model/paths";
import { useRun } from "./queries";

const RULE = {
	masked: { label: "masked", tone: "warning" },
	never_leaves: { label: "never leaves", tone: "destructive" },
} as const;

const when = (iso: string | null | undefined) =>
	iso
		? new Date(iso).toLocaleString([], {
				day: "numeric",
				month: "short",
				hour: "2-digit",
				minute: "2-digit",
			})
		: "never";

function Row({ label, children }: { label: string; children: ReactNode }) {
	return (
		<div className="grid grid-cols-[110px_1fr] items-start gap-2">
			<span className="text-muted-foreground text-sm">{label}</span>
			<div className="flex min-w-0 flex-col gap-1">{children}</div>
		</div>
	);
}

type Scope = {
	world?: string;
	models?: Record<string, number | null>;
	hidden?: string[];
	window?: [string | null, string | null] | null;
	regions?: string[] | null;
	guardrails?: { name: string; rule: keyof typeof RULE; target: string }[];
};

export function ReadFrom({
	graph,
	run,
	panel,
	onClose,
}: {
	graph: string;
	run: string;
	/** The panel's title, to name what was read. */
	panel: string;
	onClose: () => void;
}) {
	const detail = useRun(graph, run);
	const d = detail.data;
	const scope = (d?.scope ?? null) as Scope | null;
	const world = scope?.world ?? "default";
	const window = scope?.window?.some(Boolean)
		? `window ${scope.window?.map((t) => (t ? when(t) : "…")).join(" – ")}`
		: null;

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent className="sm:max-w-xl">
				<DialogHeader>
					<DialogTitle>Read from</DialogTitle>
					<DialogDescription>
						{d
							? `${panel} · run at ${when(d.run.created_at)} · ${d.run.took_ms.toLocaleString()} ms · ${d.run.rows.toLocaleString()} rows`
							: panel}
					</DialogDescription>
				</DialogHeader>
				{detail.isPending && <Loading />}
				{detail.isError && (
					<ErrorAlert
						error={detail.error}
						onRetry={() => void detail.refetch()}
					/>
				)}
				{d && (
					<div className="flex flex-col gap-3">
						<Row label="Model">
							{d.versions.length ? (
								d.versions.map((v) => (
									<span key={v.model}>
										<b>
											{v.model} v{v.number}
										</b>{" "}
										<span className="text-muted-foreground">
											published {when(v.published_at)}
											{v.published_by ? ` by ${v.published_by}` : ""}
											{v.note ? ` · “${v.note}”` : ""}
										</span>
									</span>
								))
							) : (
								<span className="text-muted-foreground">
									No model version was recorded for this run.
								</span>
							)}
						</Row>
						<Row label="World">
							{scope ? (
								<>
									<span>
										<b>{world}</b>{" "}
										<span className="text-muted-foreground">
											as it was at {when(d.run.created_at)}
										</span>
									</span>
									<span className="text-muted-foreground text-sm">
										{[
											`sees ${Object.keys(scope.models ?? {}).join(", ") || "no model"}`,
											scope.hidden?.length
												? `hides ${scope.hidden.join(", ")}`
												: null,
											window,
											scope.regions?.length
												? `regions ${scope.regions.join(", ")}`
												: null,
										]
											.filter(Boolean)
											.join(" · ")}
									</span>
								</>
							) : (
								<span className="text-muted-foreground">
									This run was recorded before scopes were kept.
								</span>
							)}
						</Row>
						<Row label="Guardrails">
							{scope?.guardrails?.length ? (
								scope.guardrails.map((g) => (
									<span key={g.name} className="flex items-center gap-1.5">
										<Badge
											variant="soft"
											size="xs"
											tone={RULE[g.rule]?.tone ?? "warning"}
										>
											{RULE[g.rule]?.label ?? g.rule}
										</Badge>
										<b>{g.name}</b>
										<code className="font-mono text-muted-foreground text-xs">
											{g.target}
										</code>
									</span>
								))
							) : (
								<span className="text-muted-foreground">None in force.</span>
							)}
						</Row>
						{d.deprecated.length > 0 && (
							<Row label="Deprecated">
								{d.deprecated.map((name) => (
									<span key={name} className="flex items-center gap-1.5">
										<Badge variant="soft" size="xs" tone="warning">
											deprecated
										</Badge>
										<code className="font-mono text-xs">{name}</code>
									</span>
								))}
							</Row>
						)}
						<Row label="Query">
							<pre className="max-h-48 overflow-auto rounded-control border bg-background px-2.5 py-2 font-mono text-xs">
								{JSON.stringify(d.shape, null, 2)}
							</pre>
						</Row>
					</div>
				)}
				<DialogFooter className="items-center sm:justify-start">
					{d?.versions.map((v) => (
						<Button key={v.model} variant="link" size="sm" asChild>
							<Link to={modelPaths.model(graph, v.model, "versions")}>
								Open {v.model} v{v.number}
							</Link>
						</Button>
					))}
					{scope && (
						<Button variant="link" size="sm" asChild>
							<Link to={modelPaths.world(graph, world)}>Open the World</Link>
						</Button>
					)}
					<span className="ml-auto whitespace-nowrap text-muted-foreground text-sm">
						Values are never kept in the log.
					</span>
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}
