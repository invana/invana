/**
 * Agents › Agents: the person's agents in every Graph, the four built-ins first (Explore, Model, Access, Agents,
 * the assistant of each product, marked **built in** with what it does), then their own, in the engine's order. A row
 * names the agent (with **new** when it was added today, and its LLM's story when runs were refused since it started
 * sending there), its job
 * (or **Sees nothing**), the LLM it runs on, its runs in the last 30 days and its last run; the name opens
 * the agent. The header counts today's runs. **New agent** opens the modal.
 *
 * Under the table one note calls out an agent with no job (it sees nothing until a policy is attached) and an agent
 * whose runs were refused since it moved to its LLM, with **Check access** for it.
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
import { Info } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { accessPaths } from "@/access/paths";
import { ago } from "@/app/ago";
import { count } from "@/app/PageTitle";
import { Note, PageHeader, when } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { BUILTINS, type BuiltinKey } from "@/assistant/builtins";
import { NewAgentDialog } from "./NewAgentDialog";
import { JobChip, llmLabel } from "./parts";
import { agentPaths } from "./paths";
import {
	startOfToday,
	useAgentCounts,
	useAgents,
	useRunsToday,
} from "./queries";

export function AgentsPage() {
	const agents = useAgents();
	const counts = useAgentCounts();
	const today = useRunsToday();
	const [creating, setCreating] = useState(false);
	const dayStart = startOfToday();
	const navigate = useNavigate();
	const blind = agents.data?.filter((a) => !a.job) ?? [];
	const builtins = counts.data?.builtin ?? 0;
	const moved = agents.data?.find(
		(a) => a.refused_runs_since > 0 && a.sends_since,
	);

	return (
		<div className="flex h-full flex-col bg-card">
			<PageHeader
				icon={null}
				title="Agents"
				lead={[
					"yours · every Graph",
					counts.data ? `${counts.data.builtin} built in` : null,
					counts.data ? `${counts.data.own} your own` : null,
					today.data !== undefined ? `${count(today.data, "run")} today` : null,
				]
					.filter(Boolean)
					.join(" · ")}
				actions={
					<Button size="sm" onClick={() => setCreating(true)}>
						New agent
					</Button>
				}
			/>
			<div className="min-h-0 flex-1 overflow-auto">
				<div className="flex flex-col gap-4 px-6 pt-4 pb-24">
					{agents.isPending ? (
						<Loading />
					) : agents.isError ? (
						<ErrorAlert error={agents.error} onRetry={() => agents.refetch()} />
					) : agents.data.length === 0 ? (
						<EmptyState
							title="No agents yet"
							description="An agent is instructions and the LLM it runs on; it runs when you run it."
						/>
					) : (
						<>
							<div className="border">
								<Table>
									<TableHeader>
										<TableRow>
											<TableHead>Agent</TableHead>
											<TableHead>Access policy</TableHead>
											<TableHead>LLM</TableHead>
											<TableHead>Runs · 30 d</TableHead>
											<TableHead>Last run</TableHead>
										</TableRow>
									</TableHeader>
									<TableBody>
										{agents.data.map((a) => (
											<TableRow key={a.id}>
												<TableCell>
													<Link
														to={agentPaths.agent(a.id)}
														className="font-semibold hover:underline"
													>
														{a.name}
													</Link>
													{a.builtin_key && (
														<Badge
															variant="soft"
															size="sm"
															tone="info"
															className="ml-2"
														>
															built in
														</Badge>
													)}
													{a.created_at >= dayStart && (
														<Badge
															variant="soft"
															size="sm"
															tone="info"
															className="ml-2"
														>
															new
														</Badge>
													)}
													{a.builtin_key ? (
														<div className="text-muted-foreground text-sm">
															{BUILTINS[a.builtin_key as BuiltinKey]?.does}
														</div>
													) : a.created_at >= dayStart ? (
														<div className="text-muted-foreground text-sm">
															added {ago(a.created_at)}
														</div>
													) : null}
													{a.refused_runs_since > 0 && a.sends_since && (
														<div className="text-sm text-warning">
															moved to {a.connection ?? "its LLM"} at{" "}
															{when(a.sends_since)} · {a.refused_runs_since}{" "}
															refused since
														</div>
													)}
												</TableCell>
												<TableCell>
													<JobChip
														job={a.job}
														onOpen={
															a.job
																? () =>
																		navigate(
																			accessPaths.policy(
																				a.job?.policy_id ?? "",
																			),
																		)
																: undefined
														}
													/>
												</TableCell>
												<TableCell className="font-mono">
													{llmLabel(a.connection, a.llm)}
												</TableCell>
												<TableCell className="tabular-nums">
													{a.runs.toLocaleString()}
												</TableCell>
												<TableCell className="text-muted-foreground text-sm">
													{a.last_run_at ? ago(a.last_run_at) : "never"}
												</TableCell>
											</TableRow>
										))}
									</TableBody>
								</Table>
							</div>
							{(builtins > 0 || blind.length > 0 || moved) && (
								<Note icon={<Info />}>
									{builtins > 0 && (
										<>
											Explore, Model, Access and Agents are built in: one per
											product, each the assistant you talk to there. Tune them
											as any agent; they cannot be deleted.{" "}
										</>
									)}
									{blind.length > 0 && (
										<>
											{blind.map((a) => a.name).join(", ")}{" "}
											{blind.length === 1 ? "sees" : "see"} nothing until a
											policy is attached.{" "}
										</>
									)}
									{moved?.sends_since && (
										<>
											{moved.name} was moved to {moved.connection ?? "its LLM"}{" "}
											at {when(moved.sends_since)} and its runs are refused
											there:{" "}
											<Link
												to={accessPaths.check(moved.id)}
												className="text-info hover:underline"
											>
												Check access
											</Link>
											.
										</>
									)}
								</Note>
							)}
						</>
					)}
					{creating && <NewAgentDialog onClose={() => setCreating(false)} />}
				</div>
			</div>
		</div>
	);
}
