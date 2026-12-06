/**
 * Run it, in a modal: the Graph to run in and, optionally, a task (none: "Do the job your instructions
 * describe."). The run's steps stream in as they happen; when it ends, its runs open from here.
 *
 * The run lasts as long as its stream, so closing the modal while it runs stops it; the modal says so.
 *
 *     <RunItDialog agent={agent} onClose={() => setRunning(false)} />
 */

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
import { problemMessage } from "@invana-studio/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useNavigate } from "react-router";
import { limitNote } from "@/assistant/conversation";
import type { ToolCall } from "@/assistant/queries";
import { useGraphs } from "@/model/queries";
import { agentPaths } from "./paths";
import { type Agent, agentKeys, runAgent } from "./queries";

type Phase = "ready" | "running" | "answered" | "stopped" | "failed";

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
	const [message, setMessage] = useState<string | null>(null);
	const [limited, setLimited] = useState<string | undefined>();
	const abort = useRef<AbortController | null>(null);

	const start = async (e: React.FormEvent) => {
		e.preventDefault();
		const controller = new AbortController();
		abort.current = controller;
		setPhase("running");
		setSteps([]);
		setMessage(null);
		setLimited(undefined);
		try {
			for await (const event of runAgent(
				agent.id,
				{ graph, task: task.trim() || null },
				controller.signal,
			)) {
				if (event.event === "step") setSteps((now) => [...now, event.data]);
				else if (event.event === "done") {
					setPhase(event.data.state);
					setLimited(limitNote(event.data.limit, event.data.limit_at));
				} else if (event.event === "error") {
					setPhase("failed");
					setMessage(event.data.detail);
				}
			}
		} catch (error) {
			if (controller.signal.aborted) return;
			setPhase("failed");
			setMessage(problemMessage(error));
		} finally {
			abort.current = null;
			void queries.invalidateQueries({ queryKey: agentKeys.all });
		}
	};

	const close = () => {
		abort.current?.abort();
		onClose();
	};

	const ended = phase !== "ready" && phase !== "running";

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
								<RunStatusText
									status={
										phase === "answered"
											? "succeeded"
											: phase === "stopped"
												? "cancelled"
												: phase
									}
									label={
										phase === "running"
											? "Running… closing this stops it"
											: phase === "answered"
												? "Finished"
												: phase === "stopped"
													? "Stopped"
													: "Failed"
									}
								/>
								{limited && <p className="text-muted-foreground">{limited}</p>}
								{message && (
									<p role="alert" className="text-destructive">
										{message}
									</p>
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
