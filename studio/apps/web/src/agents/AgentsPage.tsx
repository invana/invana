/**
 * Agents › Agents: the person's agents in every Graph, the Assistant first. A row names the agent (with **new**
 * when it was added today, and its LLM's story when runs were refused since it started sending there), its job
 * (or **Sees nothing**), the LLM it runs on, its runs in the last 30 days and its last run; the name opens
 * the agent. The header counts today's runs. **New agent** opens the modal.
 *
 * An agent with no job is called out under the table: it is not run until a policy is attached.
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
import { Link } from "react-router";
import { ago } from "@/app/ago";
import { count } from "@/app/PageTitle";
import { Note, PageHeader, when } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { NewAgentDialog } from "./NewAgentDialog";
import { JobChip, llmLabel } from "./parts";
import { agentPaths } from "./paths";
import { startOfToday, useAgents, useRunsToday } from "./queries";

export function AgentsPage() {
	const agents = useAgents();
	const today = useRunsToday();
	const [creating, setCreating] = useState(false);
	const dayStart = startOfToday();
	const blind = agents.data?.filter((a) => !a.job) ?? [];

	return (
		<div className="flex h-full flex-col bg-card">
			<PageHeader
				icon={null}
				title="Agents"
				lead={[
					"yours · every Graph",
					agents.data ? count(agents.data.length, "agent") : null,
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
													{a.builtin ? (
														<div className="text-muted-foreground text-sm">
															the assistant · built in
														</div>
													) : a.created_at >= dayStart ? (
														<div className="text-muted-foreground text-sm">
															added {ago(a.created_at)}
														</div>
													) : null}
													{a.refused_runs_since > 0 && a.sends_since && (
														<div className="text-sm text-warning">
															sends to {a.connection ?? "its LLM"} since{" "}
															{when(a.sends_since)} · {a.refused_runs_since}{" "}
															refused since
														</div>
													)}
												</TableCell>
												<TableCell>
													<JobChip job={a.job} />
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
							{blind.length > 0 && (
								<Note icon={<Info />}>
									{blind.map((a) => a.name).join(", ")}{" "}
									{blind.length === 1 ? "sees" : "see"} nothing until a policy
									is attached, so {blind.length === 1 ? "it is" : "they are"}{" "}
									not run.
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
