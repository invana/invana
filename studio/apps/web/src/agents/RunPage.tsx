/**
 * A run (AGP-7): what it was (agent, its job and cap, from, sent to, LLM and any fallback, tokens, its steps
 * by kind, how long it took), its trace on the kit's Gantt (a row per step on the run's clock, each with its
 * line — "2 rows · 38 ms" for a query —, a kind filter, **Open failures**), each question's answer, and a step
 * docked beside the trace (the first refused one open): why it was refused (the policy, the side, the target),
 * what was sent and what the agent did, where to fix it (a tool its job denies: **Ask** or **Allow** in that
 * job), and, after a fresh sign-in, what was sent. A run waiting for the person opens on its waiting step: the
 * approval card, decided here, and the run carries on.
 *
 * A running run reads again every few seconds; **Stop** ends it before its next step. A conversation's run
 * opens in its Graph with the assistant on it.
 */

import {
	Badge,
	Button,
	Eyebrow,
	Gantt,
	type GanttRow,
	type GanttStatus,
	MultiFilterChip,
	PropertyList,
	PropertyRow,
} from "@invana/ui";
import { useQueryClient } from "@tanstack/react-query";
import { Bot, Server, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { Named, PlaceTag } from "@/access/parts";
import { accessPaths } from "@/access/paths";
import { useCrumbName } from "@/app/crumbNames";
import { useProblemWords } from "@/app/Disconnected";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { count } from "@/app/PageTitle";
import { PageHeader, PolicyName } from "@/app/pageParts";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { assistantKeys, stopRun, useRequests } from "@/assistant/queries";
import { tokens, took } from "@/conversations/format";
import { explorePaths } from "@/explore/paths";
import { isNotFound } from "@/model/isNotFound";
import { modelPaths } from "@/model/paths";
import { JobChip, kindLabel, STEP_KINDS, StepKind } from "./parts";
import { agentPaths } from "./paths";
import {
	agentKeys,
	type RunDetail,
	type RunStep,
	readStepEvent,
	type StepEvent,
	setToolMode,
	useAgents,
	useRun,
} from "./queries";
import { RequestCard } from "./RequestCard";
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

/** A bar's fill per kind on the trace; a refused step is red whatever its kind. */
const FILL: Record<string, string> = {
	llm: "bg-data-aqua",
	query: "bg-success",
	question: "bg-muted-foreground",
	answer: "bg-muted-foreground",
};

function fillOf(s: RunStep): string | undefined {
	return s.state === "refused" ? "bg-destructive" : FILL[s.kind];
}

/** When a turn ended: its last step's end, else its start and how long it took. */
function turnEnd(
	run: RunDetail,
	n: number,
	startedAt: string,
	tookMs: number,
): string {
	const last = run.run_steps.filter((s) => s.turn_n === n).at(-1);
	const end = last
		? new Date(last.created_at).getTime() + last.took_ms
		: new Date(startedAt).getTime() + tookMs;
	return new Date(end).toISOString();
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

/**
 * Where a conversation run opens in the panel, as `?assistant=<session>`: the product of the built-in it is with
 * (Explore and Model in its Graph), else Agents, whose History lists the person's own agents' conversations in any
 * Graph or none. The run's id is its session's.
 */
function conversationAt(run: RunDetail, builtin: string | null | undefined) {
	const graph = run.graph;
	const page =
		builtin === "explore" && graph
			? explorePaths.home(graph)
			: builtin === "model" && graph
				? modelPaths.global(graph)
				: builtin === "access"
					? accessPaths.home()
					: agentPaths.agents();
	return `${page}${page.includes("?") ? "&" : "?"}assistant=${run.id}`;
}

function Loaded({ run }: { run: RunDetail }) {
	useCrumbName(run.id, started(run.created_at));
	const navigate = useNavigate();
	const agents = useAgents();
	const builtin = agents.data?.find((a) => a.id === run.agent_id)?.builtin_key;
	const [kinds, setKinds] = useState<string[]>([]);
	// A waiting run opens on the step that waits; any other on its first refused step.
	const [open, setOpen] = useState<string | null>(
		() =>
			(run.state === "waiting"
				? run.run_steps.filter((s) => s.state === "open").at(-1)
				: run.run_steps.find((s) => s.state === "refused")
			)?.id ?? null,
	);
	const [stopping, setStopping] = useState(false);
	const steps = run.run_steps.filter(
		(s) => kinds.length === 0 || kinds.includes(s.kind),
	);
	const failures = run.run_steps.filter(
		(s) => s.state === "refused" || s.state === "failed",
	);
	const step = run.run_steps.find((s) => s.id === open);
	const lastTurn = run.turns.at(-1);
	const sentPrivate =
		run.run_steps.find((s) => s.kind === "llm" && s.private != null)?.private ??
		null;

	const stepRow = (s: RunStep): GanttRow => ({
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
		summary: s.line,
		fill: fillOf(s),
	});
	const marker = (
		key: string,
		word: "question" | "answer",
		at: string,
		summary: string,
	): GanttRow => ({
		key,
		label: <span className="text-muted-foreground">{word}</span>,
		startedAt: at,
		durationMs: 0,
		status: "succeeded",
		summary,
		fill: FILL[word],
	});
	// The trace reads as the run went: each question, its steps, then its answer; a kind filter shows steps only.
	const rows: GanttRow[] =
		kinds.length > 0
			? steps.map(stepRow)
			: [
					...run.turns.flatMap((t) => [
						marker(`q-${t.n}`, "question", t.created_at, t.question),
						...steps.filter((s) => s.turn_n === t.n).map(stepRow),
						...(t.state === "running"
							? []
							: [
									marker(
										`a-${t.n}`,
										"answer",
										turnEnd(run, t.n, t.created_at, t.took_ms),
										t.answer_line,
									),
								]),
					]),
					...steps.filter((s) => s.turn_n === null).map(stepRow),
				];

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
								disabled={!agents.data}
								onClick={() => navigate(conversationAt(run, builtin))}
							>
								Open the conversation
							</Button>
						)}
					</>
				}
			/>
			<div className="min-h-0 flex-1 overflow-auto">
				<div className="flex flex-col gap-4 px-6 pt-4 pb-24">
					<Section title="This run">
						<PropertyList
							labelWidth={110}
							className="grid gap-x-6 lg:grid-cols-[1fr_1.4fr_1fr] [&>*]:border-b [&>*]:py-1"
						>
							<PropertyRow label="Agent">
								{run.agent_id ? run.agent : "agent deleted"}
							</PropertyRow>
							<PropertyRow label="Job">
								<JobChip
									job={run.job ? { ...run.job, drafted_for_it: false } : null}
									onOpen={
										run.job
											? () =>
													navigate(accessPaths.policy(run.job?.policy_id ?? ""))
											: undefined
									}
								/>
							</PropertyRow>
							<PropertyRow label="Cap">
								{run.cap ? (
									<PolicyName
										name={run.cap.name}
										onOpen={() =>
											navigate(accessPaths.policy(run.cap?.policy_id ?? ""))
										}
									/>
								) : (
									"—"
								)}
							</PropertyRow>
							<PropertyRow label="Graph" mono>
								{run.graph}
							</PropertyRow>
							<PropertyRow label="Sent to">
								{run.destination ? (
									<Named
										icon={<Server aria-hidden />}
										name={run.destination}
										kind="LLM provider"
										tag={
											sentPrivate != null ? (
												<PlaceTag isPrivate={sentPrivate} />
											) : undefined
										}
									/>
								) : (
									"—"
								)}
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
					</Section>
					<div
						className={
							step
								? "grid grid-cols-[minmax(0,1fr)_460px] items-start gap-5"
								: "flex flex-col"
						}
					>
						<div className="flex min-w-0 flex-col gap-4">
							<Section
								title={`Steps · ${run.steps}`}
								aside={
									<div className="flex items-center gap-2">
										<MultiFilterChip
											label="Kind:"
											allLabel="all"
											options={STEP_KINDS}
											value={kinds}
											onChange={setKinds}
										/>
										<Button
											size="sm"
											variant="ghost"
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
										labelWidth={300}
										origin={run.created_at}
										openEnded={run.state === "running"}
										formatDuration={took}
										selectedKey={step?.id ?? null}
										onSelectRow={(key) =>
											setOpen(
												run.run_steps.some((s) => s.id === key) ? key : null,
											)
										}
									/>
								)}
							</Section>
						</div>
						{step && (
							<StepPanel step={step} run={run} onClose={() => setOpen(null)} />
						)}
					</div>
				</div>
			</div>
		</div>
	);
}

/** A part of the run page under its eyebrow (`THIS RUN`, `STEPS · 6`), with an aside at the right, in a bordered card. */
function Section({
	title,
	aside,
	children,
}: {
	title: string;
	aside?: ReactNode;
	children: ReactNode;
}) {
	return (
		<section className="flex flex-col gap-2">
			<div className="flex min-h-7 items-center gap-2">
				<Eyebrow>{title}</Eyebrow>
				<span className="flex-1" />
				{aside}
			</div>
			<div className="border bg-card p-3">{children}</div>
		</section>
	);
}

/** One part of the step panel: its muted label, then its words. */
function Part({ label, children }: { label: string; children: ReactNode }) {
	return (
		<div className="flex flex-col gap-1 border-t pt-3">
			<span className="font-semibold text-sm">{label}</span>
			<div className="text-sm">{children}</div>
		</div>
	);
}

/**
 * One step, docked beside the trace (460px): for a refused step what it tried, why, what was sent, what the agent
 * did, and where to fix it; for any step what it carried. What was sent shows after a fresh sign-in.
 */
function StepPanel({
	step,
	run,
	onClose,
}: {
	step: RunStep;
	run: RunDetail;
	onClose: () => void;
}) {
	const words = useProblemWords();
	const fresh = useFreshSignIn();
	const queries = useQueryClient();
	const [event, setEvent] = useState<StepEvent | null>(null);
	const [error, setError] = useState<unknown>(null);
	const [fixed, setFixed] = useState<{
		mode: "ask" | "allow";
		agents: number;
	} | null>(null);
	const refusal = step.refusal_detail as Refusal | null;
	// A tool its job denies is fixed in one click: Ask or Allow in that policy, a fresh sign-in.
	const canFix =
		step.kind === "tool" &&
		step.refusal === "access.tool_denied" &&
		refusal?.side === "job" &&
		!!refusal.policy_id;
	const fix = async (mode: "ask" | "allow") => {
		if (!refusal?.policy_id) return;
		setError(null);
		try {
			const done = await fresh.run(() =>
				setToolMode(
					refusal.policy_id as string,
					step.connection_id ?? null,
					step.name,
					mode,
				),
			);
			if (done) setFixed({ mode, agents: done.agents });
		} catch (e) {
			setError(e);
		}
	};
	// The request a waiting step holds: the run's, while the run waits.
	const requests = useRequests();
	const request =
		run.state === "waiting" && step.state === "open"
			? requests.data?.find(
					(r) => r.step_id === step.id && r.state === "pending",
				)
			: undefined;
	const settled = () => {
		void queries.invalidateQueries({ queryKey: agentKeys.all });
		void queries.invalidateQueries({ queryKey: assistantKeys.requests });
	};
	const n = run.run_steps.findIndex((s) => s.id === step.id) + 1;
	const agent = run.agent_id;

	const reveal = async () => {
		setError(null);
		try {
			const read = await fresh.run(() => readStepEvent(step.id));
			if (read) setEvent(read);
		} catch (e) {
			setError(e);
		}
	};

	return (
		<aside
			aria-label="Step"
			className="sticky top-0 flex flex-col gap-3 border bg-card p-4"
		>
			<div className="flex items-start gap-2">
				<div className="flex min-w-0 flex-col gap-0.5">
					<h2 className="font-semibold text-base">
						{step.state === "refused"
							? "Refused"
							: request
								? "Waiting"
								: kindLabel(step.kind)}{" "}
						· <span className="font-mono">{step.name}</span>
					</h2>
					<span className="text-muted-foreground text-sm">
						{new Date(step.created_at).toLocaleTimeString([], {
							hour: "2-digit",
							minute: "2-digit",
							second: "2-digit",
						})}{" "}
						· {run.agent_id ? run.agent : "agent deleted"} · step {n} of{" "}
						{run.run_steps.length}
					</span>
				</div>
				<span className="flex-1" />
				<Button
					size="icon"
					variant="ghost"
					aria-label="Close"
					onClick={onClose}
				>
					<X aria-hidden />
				</Button>
			</div>
			{step.state === "refused" ? (
				<>
					<Part label="Why">
						<p>{refusal?.detail ?? step.refusal}</p>
						{refusal?.policy && (
							<p className="text-muted-foreground">
								{refusal.policy_id ? (
									<Link
										to={accessPaths.policy(refusal.policy_id)}
										className="text-info hover:underline"
									>
										{refusal.policy}
									</Link>
								) : (
									refusal.policy
								)}
								{refusal.side && ` · held by ${refusal.side}`}
								{refusal.target && ` · ${refusal.target}`}
							</p>
						)}
					</Part>
					<Part label="Sent">
						nothing: {step.connection ?? "it"} got no call
					</Part>
					<Part label="The agent">
						was told it is not available, and carried on
					</Part>
					<Part label="Fix it">
						{canFix &&
							(fixed === null ? (
								<span className="flex flex-col items-start gap-1">
									<span>
										Set {step.name} to Ask or Allow in {refusal?.policy}
									</span>
									<span className="flex flex-wrap gap-2">
										<Button size="sm" onClick={() => fix("ask")}>
											Ask in {refusal?.policy}
										</Button>
										<Button
											size="sm"
											variant="outline"
											onClick={() => fix("allow")}
										>
											Allow in {refusal?.policy}
										</Button>
									</span>
									<span className="text-muted-foreground">
										Ask waits for you at each call; Allow runs it.{" "}
										{refusal?.policy} is a shared policy: every agent with it as
										its job gets the same.
									</span>
								</span>
							) : (
								<p className="text-success">
									{step.name} is {fixed.mode === "ask" ? "Ask" : "Allow"} in{" "}
									{refusal?.policy}, for {count(fixed.agents, "agent")}. The
									next run{" "}
									{fixed.mode === "ask"
										? "asks you before it calls it"
										: "may call it"}
									.
								</p>
							))}
						<span className="mt-2 flex flex-wrap gap-2">
							{refusal?.policy_id && (
								<Button
									asChild
									size="sm"
									variant={canFix ? "outline" : "default"}
								>
									<Link to={accessPaths.policy(refusal.policy_id)}>
										Open {refusal.policy ?? "the policy"}
									</Link>
								</Button>
							)}
							{agent && (
								<Button asChild size="sm" variant="outline">
									<Link to={accessPaths.check(agent)}>Check access</Link>
								</Button>
							)}
						</span>
					</Part>
				</>
			) : request ? (
				<>
					<RequestCard
						request={request}
						onEvent={(e) => e.event === "step" && settled()}
						onSettled={settled}
					/>
					<p className="text-muted-foreground text-sm">
						Approve once runs these arguments as saved. Approve for this
						conversation lets {request.tool} run again in it without asking. To
						stop asking for every run, set Allow in{" "}
						{run.job ? (
							<Link
								to={accessPaths.policy(run.job.policy_id)}
								className="text-info hover:underline"
							>
								{run.job.name} › Tools
							</Link>
						) : (
							"its job › Tools"
						)}
						.
					</p>
				</>
			) : (
				<PropertyList>
					<PropertyRow label="Kind">{kindLabel(step.kind)}</PropertyRow>
					<PropertyRow label="Sent to">
						{step.connection ? (
							<Named
								icon={<Server aria-hidden />}
								name={step.connection}
								tag={
									step.private != null ? (
										<PlaceTag isPrivate={step.private} />
									) : undefined
								}
							/>
						) : (
							"—"
						)}
					</PropertyRow>
					<PropertyRow label="Fields">{step.fields}</PropertyRow>
					<PropertyRow label="Tokens">
						{tokens(step.tokens_in, step.tokens_out)}
					</PropertyRow>
				</PropertyList>
			)}
			{event ? (
				<Part label="What was sent">
					{event.sent ? (
						<pre className="whitespace-pre-wrap border bg-muted/40 p-2 font-mono text-sm">
							{event.sent}
						</pre>
					) : (
						<p className="text-muted-foreground">Nothing was sent.</p>
					)}
					{event.carried.length > 0 && (
						<p className="text-muted-foreground">
							Carried: {event.carried.join(", ")}
						</p>
					)}
				</Part>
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
			{error != null && (
				<p role="alert" className="text-sm text-destructive">
					{words(error)}
				</p>
			)}
			<Button asChild size="sm" variant="ghost" className="self-start">
				<Link to={`${accessPaths.events()}?event=${step.id}`}>
					See this step in Events
				</Link>
			</Button>
			{fresh.dialog}
		</aside>
	);
}
