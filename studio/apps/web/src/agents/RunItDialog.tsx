/**
 * Run it, in a modal: the Graph to run in and, optionally, a task (none: "Do the job your instructions
 * describe."). The run's steps stream in as they happen; when it ends, its runs open from here. A tool its job
 * sets to **Ask** waits here on the approval card; decided, the run streams on in the same place.
 *
 * The run lasts as long as its stream, so closing the modal while it runs stops it; the modal says so.
 *
 *     <RunItDialog agent={agent} onClose={() => setRunning(false)} />
 */

import { AlertBlock } from "@invana/blocks";
import {
	Field,
	FieldDescription,
	FieldGroup,
	FieldLabel,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
	Textarea,
} from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	RunStatusText,
} from "@invana/ui";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useNavigate } from "react-router";
import { ProblemAlert } from "@/app/ProblemAlert";
import { limitNote } from "@/assistant/conversation";
import type { ToolCall, ToolRequest, TurnEvent } from "@/assistant/queries";
import { useGraphs } from "@/model/queries";
import { agentPaths } from "./paths";
import { type Agent, agentKeys, runAgent } from "./queries";
import { RequestCard } from "./RequestCard";

type Phase =
	| "ready"
	| "running"
	| "waiting"
	| "answered"
	| "stopped"
	| "failed";

export function RunItDialog({
	agent,
	onClose,
}: {
	agent: Agent;
	onClose: () => void;
}) {
	const navigate = useNavigate();
	const queries = useQueryClient();
	const graphs = useGraphs();
	const [graph, setGraph] = useState("");
	const [task, setTask] = useState("");
	const [phase, setPhase] = useState<Phase>("ready");
	const [steps, setSteps] = useState<ToolCall[]>([]);
	const [failure, setFailure] = useState<unknown>(null);
	const [limited, setLimited] = useState<string | undefined>();
	const [request, setRequest] = useState<ToolRequest | null>(null);
	const abort = useRef<AbortController | null>(null);

	/** One of the run's events, as the run streams and again as it carries on after a request is decided. */
	const draw = (event: TurnEvent) => {
		if (event.event === "step") setSteps((now) => [...now, event.data]);
		else if (event.event === "request") setRequest(event.data);
		else if (event.event === "done") {
			setPhase(event.data.state);
			setLimited(limitNote(event.data.limit, event.data.limit_at));
		} else if (event.event === "error") {
			setPhase("failed");
			setFailure(event.data);
		}
	};

	const start = async (e: React.FormEvent) => {
		e.preventDefault();
		const controller = new AbortController();
		abort.current = controller;
		setPhase("running");
		setSteps([]);
		setFailure(null);
		setLimited(undefined);
		setRequest(null);
		try {
			for await (const event of runAgent(
				agent.id,
				{ graph, task: task.trim() || null },
				controller.signal,
			))
				draw(event);
		} catch (error) {
			if (controller.signal.aborted) return;
			setPhase("failed");
			setFailure(error);
		} finally {
			abort.current = null;
			void queries.invalidateQueries({ queryKey: agentKeys.all });
		}
	};

	const close = () => {
		abort.current?.abort();
		onClose();
	};

	const ended = phase !== "ready" && phase !== "running" && phase !== "waiting";

	return (
		<Dialog open onOpenChange={(open) => !open && close()}>
			<DialogContent className="sm:max-w-xl">
				<form onSubmit={start}>
					<FieldGroup>
						<DialogHeader>
							<DialogTitle>Run {agent.name}</DialogTitle>
							<DialogDescription>
								It runs once, now, in the Graph you pick, under its job.
							</DialogDescription>
						</DialogHeader>
						<Field>
							<FieldLabel htmlFor="run-graph">Graph</FieldLabel>
							<Select
								value={graph}
								onValueChange={setGraph}
								disabled={phase !== "ready"}
							>
								<SelectTrigger id="run-graph">
									<SelectValue placeholder="Pick a Graph" />
								</SelectTrigger>
								<SelectContent>
									{graphs.data?.map((g) => (
										<SelectItem key={g.name} value={g.name}>
											{g.name}
										</SelectItem>
									))}
								</SelectContent>
							</Select>
						</Field>
						<Field>
							<FieldLabel htmlFor="run-task">Task</FieldLabel>
							<Textarea
								id="run-task"
								maxLength={4000}
								rows={3}
								value={task}
								disabled={phase !== "ready"}
								placeholder="Do the job your instructions describe."
								onChange={(e) => setTask(e.target.value)}
							/>
							<FieldDescription>
								Optional; on top of its instructions.
							</FieldDescription>
						</Field>
						{phase !== "ready" && (
							<div
								aria-live="polite"
								className="flex flex-col gap-1 border p-3 text-sm"
							>
								{steps.map((s, i) => (
									// biome-ignore lint/suspicious/noArrayIndexKey: steps only append, so each keeps its place
									<span key={i} className="font-mono">
										{s.summary ? `${s.name} · ${s.summary}` : s.name}
										{s.outcome !== "ok" && (
											<span className="text-destructive"> · {s.outcome}</span>
										)}
									</span>
								))}
								{request && (
									<RequestCard
										key={request.id}
										request={request}
										onEvent={(e) => {
											// decided: the run carries on until its next `done`
											if (e.event === "step") setPhase("running");
											draw(e);
										}}
										onSettled={() =>
											void queries.invalidateQueries({
												queryKey: agentKeys.all,
											})
										}
									/>
								)}
								<RunStatusText
									status={
										phase === "answered"
											? "succeeded"
											: phase === "stopped"
												? "cancelled"
												: phase === "waiting"
													? "awaiting_approval"
													: phase
									}
									label={
										phase === "running"
											? "Running… closing this stops it"
											: phase === "waiting"
												? "Waiting for your approval"
												: phase === "answered"
													? "Finished"
													: phase === "stopped"
														? "Stopped"
														: "Failed"
									}
								/>
								{limited && (
									<AlertBlock
										spec={{
											tone: "warning",
											title: limited,
											actions: [{ id: "raise", label: "Raise the budget" }],
										}}
										onAction={() => {
											close();
											navigate(agentPaths.agent(agent.id, "llm"));
										}}
									/>
								)}
								{failure != null && (
									<ProblemAlert
										error={failure}
										fixes={{
											"attach-job": () => {
												close();
												navigate(agentPaths.agent(agent.id, "access"));
											},
										}}
									/>
								)}
							</div>
						)}
						<DialogFooter>
							<Button type="button" variant="outline" onClick={close}>
								{phase === "running" ? "Stop" : "Close"}
							</Button>
							{ended ? (
								<Button
									type="button"
									onClick={() => navigate(agentPaths.runs(agent.id))}
								>
									See its runs
								</Button>
							) : (
								<Button type="submit" disabled={!graph || phase === "running"}>
									Run it
								</Button>
							)}
						</DialogFooter>
					</FieldGroup>
				</form>
			</DialogContent>
		</Dialog>
	);
}
