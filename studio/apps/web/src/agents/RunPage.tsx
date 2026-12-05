/**
 * A run (AGP-7): what it was (agent, its job and cap, from, sent to, LLM and any fallback, tokens, its steps
 * by kind, how long it took), its trace on the kit's Gantt (a row per step on the run's clock, each with its
 * line — "2 rows · 38 ms" for a query —, a kind filter, **Open failures**), each question's answer, and a step
 * open in the right sheet: why it was refused (the policy, the side, the target) and, after a fresh sign-in,
 * what was sent.
 *
 * A running run reads again every few seconds; **Stop** ends it before its next step. A conversation's run
 * opens in its Graph with the assistant on it.
 */

import {
	Badge,
	Button,
	Gantt,
	type GanttRow,
	type GanttStatus,
	MultiFilterChip,
	PropertyList,
	PropertyRow,
	RefusalCard,
	Sheet,
	SheetContent,
	SheetDescription,
	SheetHeader,
	SheetTitle,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Bot } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { accessPaths } from "@/access/paths";
import { useCrumbName } from "@/app/crumbNames";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { count } from "@/app/PageTitle";
import { PageHeader, TableSection } from "@/app/pageParts";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { limitNote } from "@/assistant/conversation";
import { stopRun } from "@/assistant/queries";
import { tokens, took } from "@/conversations/format";
import { isNotFound } from "@/model/isNotFound";
import { modelPaths } from "@/model/paths";
import { JobChip, kindLabel, STEP_KINDS, StepKind } from "./parts";
import { agentPaths } from "./paths";
import {
	type RunDetail,
	type RunStep,
	readStepEvent,
	type StepEvent,
	useRun,
} from "./queries";
import { RunState, runFrom, started } from "./RunsPage";

const STATUS: Record<RunStep["state"], GanttStatus> = {
	open: "running",
	sent: "succeeded",
	refused: "refused",
	failed: "failed",
};

interface Refusal {
	detail?: string;
	side?: string;
	policy?: string;
	policy_id?: string;
	target?: string;
}

/** A step's line on the trace: a query's rows and time, a refusal's code. */
function stepLine(s: RunStep): string | undefined {
	if (s.refusal) return s.refusal;
	if (s.kind === "query" && s.rows !== null)
		return `${count(s.rows, "row")} · ${took(s.took_ms)}`;
	return undefined;
}

/** A run's steps by kind, in words: "6 · 2 LLM calls · 1 query". */
function byKind(run: RunDetail): string {
	return STEP_KINDS.filter((k) => run.by_kind[k.value] > 0)
		.map((k) =>
			count(
				run.by_kind[k.value],
				k.label,
				k.value === "query" ? "queries" : undefined,
			),
		)
		.join(" · ");
}

/** The answer's words: its text blocks, and how many others it showed in the conversation. */
function answerText(blocks: Record<string, unknown>[]): {
	text: string;
	more: number;
} {
	const text = blocks.filter((b) => b.kind === "text");
	return {
		text: text.map((b) => String(b.text ?? "")).join("\n\n"),
		more: blocks.length - text.length,
	};
}

export function RunPage() {
	const { run: id = "" } = useParams();
	const run = useRun(id);
	if (run.isPending) return <Loading />;
	if (run.isError)
		return isNotFound(run.error) ? (
			<NotFound thing="Run" backTo={agentPaths.runs()} backLabel="Runs" />
		) : (
			<div className="p-6">
				<ErrorAlert error={run.error} onRetry={() => run.refetch()} />
			</div>
		);
	return <Loaded run={run.data} />;
}

function Loaded({ run }: { run: RunDetail }) {
	useCrumbName(run.id, `Run · ${started(run.created_at)}`);
	const navigate = useNavigate();
	const [kinds, setKinds] = useState<string[]>([]);
	const [open, setOpen] = useState<string | null>(null);
	const [stopping, setStopping] = useState(false);
	const steps = run.run_steps.filter(
		(s) => kinds.length === 0 || kinds.includes(s.kind),
	);
	const failures = run.run_steps.filter(
		(s) => s.state === "refused" || s.state === "failed",
	);
	const step = run.run_steps.find((s) => s.id === open);
	const lastTurn = run.turns.at(-1);

	const rows: GanttRow[] = steps.map((s) => ({
		key: s.id,
		label: (
			<span className="truncate">
				<StepKind kind={s.kind} refused={s.state === "refused"} />{" "}
				<span className="font-mono">{s.name}</span>
			</span>
		),
		startedAt: s.created_at,
		durationMs: s.took_ms,
		status: STATUS[s.state],
		summary: stepLine(s),
	}));

	const stop = async () => {
		if (!lastTurn) return;
		setStopping(true);
		try {
			await stopRun(run.id);
		} finally {
			setStopping(false);
		}
	};

	return (
		<div className="flex h-full flex-col bg-card">
			<PageHeader
				icon={<Bot aria-hidden />}
				title={
					<span className="inline-flex items-center gap-2.5">
						Run · {started(run.created_at)}
						<Badge variant="outline" size="sm">
							{run.agent_id ? run.agent : "agent deleted"}
						</Badge>
					</span>
				}
				lead={
					<span className="inline-flex flex-wrap items-center gap-1.5">
						{runFrom(run)} · {took(run.took_ms)} ·
						<RunState run={run} />
					</span>
				}
				actions={
					<>
						<Button
							size="sm"
							variant="ghost"
							onClick={() => navigate(agentPaths.runs())}
						>
							Back to Runs
						</Button>
						{run.state === "running" && lastTurn && (
							<Button
								size="sm"
								variant="outline"
								disabled={stopping}
								onClick={stop}
							>
								Stop
							</Button>
						)}
						{run.source === "conversation" && (
							<Button
								size="sm"
								variant="outline"
								onClick={() =>
									navigate(
										`${modelPaths.global(run.graph)}?assistant=${run.id}`,
									)
								}
							>
								Open the conversation
							</Button>
						)}
					</>
				}
			/>
			<div className="min-h-0 flex-1 overflow-auto">
				<div className="flex flex-col gap-4 px-6 pt-4 pb-24">
					<TableSection title="This run" body="card">
						<PropertyList
							labelWidth={110}
							className="grid gap-x-6 lg:grid-cols-3 [&>*]:border-b [&>*]:py-1"
						>
							<PropertyRow label="Agent">
								{run.agent_id ? run.agent : "agent deleted"}
							</PropertyRow>
							<PropertyRow label="Job">
								<JobChip
									job={run.job ? { ...run.job, drafted_for_it: false } : null}
								/>
							</PropertyRow>
							<PropertyRow label="Cap">{run.cap?.name ?? "—"}</PropertyRow>
							<PropertyRow label="Graph" mono>
								{run.graph}
							</PropertyRow>
							<PropertyRow label="Sent to" mono>
								{run.destination ?? "—"}
							</PropertyRow>
							<PropertyRow label="LLM" mono>
								{run.llm}
							</PropertyRow>
							{run.fell_back_to && (
								<PropertyRow label="Fell back to" mono>
									{run.fell_back_to.destination ?? "—"} · {run.fell_back_to.llm}
								</PropertyRow>
							)}
							<PropertyRow label="Tokens">
								{run.tokens.toLocaleString()} ·{" "}
								{tokens(run.tokens_in, run.tokens_out)}
							</PropertyRow>
							<PropertyRow label="Steps">
								{run.steps}
								{byKind(run) && ` · ${byKind(run)}`}
								{run.refused > 0 && (
									<span className="text-destructive">
										{" "}
										· {run.refused} refused
									</span>
								)}
							</PropertyRow>
							<PropertyRow label="Took">{took(run.took_ms)}</PropertyRow>
						</PropertyList>
					</TableSection>
					<TableSection
						title={`Steps · ${run.steps}`}
						body="card"
						aside={
							<div className="flex items-center gap-2">
								<MultiFilterChip
									label="Kind"
									options={STEP_KINDS}
									value={kinds}
									onChange={setKinds}
								/>
								<Button
									size="sm"
									variant="outline"
									disabled={failures.length === 0}
									onClick={() => setOpen(failures[0]?.id ?? null)}
								>
									Open failures
								</Button>
							</div>
						}
					>
						{rows.length === 0 ? (
							<p className="text-muted-foreground text-sm">No steps yet.</p>
						) : (
							<Gantt
								rows={rows}
								origin={run.created_at}
								openEnded={run.state === "running"}
								formatDuration={took}
								selectedKey={open}
								onSelectRow={setOpen}
							/>
						)}
					</TableSection>
					{run.turns.some((t) => t.answer.length > 0) && (
						<TableSection title="Answer" body="card">
							<div className="flex flex-col gap-4">
								{run.turns.map((t) => {
									const a = answerText(t.answer);
									const limited = limitNote(t.limit, t.limit_at);
									return (
										<div key={t.n} className="flex flex-col gap-1">
											<span className="text-muted-foreground text-sm">
												{t.question}
											</span>
											{limited && (
												<span className="text-muted-foreground text-sm">
													{limited}
												</span>
											)}
											<p className="whitespace-pre-wrap">{a.text || "—"}</p>
											{a.more > 0 && (
												<span className="text-muted-foreground text-sm">
													and {count(a.more, "more block")} in the conversation
												</span>
											)}
										</div>
									);
								})}
							</div>
						</TableSection>
					)}
					{step && (
						<StepSheet
							step={step}
							agent={run.agent_id}
							onClose={() => setOpen(null)}
						/>
					)}
				</div>
			</div>
		</div>
	);
}

/** One step, in the right sheet: what it was, why it was refused and where to fix it, and what was sent. */
function StepSheet({
	step,
	agent,
	onClose,
}: {
	step: RunStep;
	agent: string | null;
	onClose: () => void;
}) {
	const fresh = useFreshSignIn();
	const [event, setEvent] = useState<StepEvent | null>(null);
	const [error, setError] = useState<string | null>(null);
	const refusal = step.refusal_detail as Refusal | null;

	const reveal = async () => {
		setError(null);
		try {
			const read = await fresh.run(() => readStepEvent(step.id));
			if (read) setEvent(read);
		} catch (e) {
			setError(problemMessage(e));
		}
	};

	return (
		<Sheet open onOpenChange={(next) => !next && onClose()}>
			<SheetContent className="flex flex-col gap-4 sm:max-w-lg">
				<SheetHeader>
					<SheetTitle>
						{step.state === "refused" ? "Refused" : kindLabel(step.kind)} ·{" "}
						<span className="font-mono">{step.name}</span>
					</SheetTitle>
					<SheetDescription>
						{new Date(step.created_at).toLocaleTimeString()} ·{" "}
						{took(step.took_ms)}
						{step.turn_n != null && ` · question ${step.turn_n}`}
					</SheetDescription>
				</SheetHeader>
				<PropertyList>
					<PropertyRow label="Kind">{kindLabel(step.kind)}</PropertyRow>
					<PropertyRow label="Sent to" mono>
						{step.connection ?? "—"}
						{step.private != null && (
							<span className="ml-2 text-muted-foreground">
								{step.private ? "Private" : "Cloud"}
							</span>
						)}
					</PropertyRow>
					<PropertyRow label="Fields">{step.fields}</PropertyRow>
					<PropertyRow label="Tokens">
						{tokens(step.tokens_in, step.tokens_out)}
					</PropertyRow>
				</PropertyList>
				{step.state === "refused" && (
					<RefusalCard
						label="Why"
						remedy={
							<span className="flex flex-wrap gap-2">
								{agent && (
									<Button asChild size="sm" variant="outline">
										<Link to={accessPaths.check(agent)}>Check access</Link>
									</Button>
								)}
								{refusal?.policy_id && (
									<Button asChild size="sm" variant="outline">
										<Link to={accessPaths.policy(refusal.policy_id)}>
											Open {refusal.policy ?? "the policy"}
										</Link>
									</Button>
								)}
							</span>
						}
					>
						<p>{refusal?.detail ?? step.refusal}</p>
						{refusal?.policy && (
							<p className="text-muted-foreground text-sm">
								Policy {refusal.policy}
								{refusal.side && ` · held by ${refusal.side}`}
								{refusal.target && ` · ${refusal.target}`}
							</p>
						)}
						<p className="text-sm">
							Sent nothing. The agent was told it is not available, and carried
							on.
						</p>
					</RefusalCard>
				)}
				{event ? (
					<TableSection title="What was sent" body="card">
						{event.sent ? (
							<pre className="whitespace-pre-wrap font-mono text-sm">
								{event.sent}
							</pre>
						) : (
							<p className="text-muted-foreground text-sm">Nothing was sent.</p>
						)}
						{event.carried.length > 0 && (
							<p className="text-muted-foreground text-sm">
								Carried: {event.carried.join(", ")}
							</p>
						)}
					</TableSection>
				) : (
					<Button
						variant="outline"
						size="sm"
						className="self-start"
						onClick={reveal}
					>
						Show what was sent
					</Button>
				)}
				{error && (
					<p role="alert" className="text-sm text-destructive">
						{error}
					</p>
				)}
				{fresh.dialog}
			</SheetContent>
		</Sheet>
	);
}
