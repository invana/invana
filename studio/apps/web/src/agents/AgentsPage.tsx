/**
 * Agents › Agents: the person's agents in every Graph, the Assistant first. A row names the agent, its job
 * (or **Sees nothing**), the LLM it runs on, its runs in the last 30 days and its last run; the name opens
 * the agent. **New agent** opens the modal.
 *
 * An agent with no job is called out under the table: it is not run until a policy is attached.
 */

import {
	Alert,
	AlertDescription,
	Button,
	EmptyState,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { EyeOff, Plus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { ago } from "@/app/ago";
import { count, PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { NewAgentDialog } from "./NewAgentDialog";
import { JobChip, llmLabel } from "./parts";
import { agentPaths } from "./paths";
import { useAgents } from "./queries";

export function AgentsPage() {
	const agents = useAgents();
	const [creating, setCreating] = useState(false);
	const blind = agents.data?.filter((a) => !a.job) ?? [];

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Agents"
				lead={[
					"yours · every Graph",
					agents.data ? count(agents.data.length, "agent") : null,
				]
					.filter(Boolean)
					.join(" · ")}
				actions={
					<Button size="sm" onClick={() => setCreating(true)}>
						<Plus />
						New agent
					</Button>
				}
			/>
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
									<TableHead className="text-right">Runs · 30 d</TableHead>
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
											{a.builtin && (
												<div className="text-muted-foreground text-sm">
													the assistant · built in
												</div>
											)}
										</TableCell>
										<TableCell>
											<JobChip job={a.job} />
										</TableCell>
										<TableCell className="font-mono">
											{llmLabel(a.connection, a.llm)}
										</TableCell>
										<TableCell className="text-right tabular-nums">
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
						<Alert>
							<EyeOff aria-hidden />
							<AlertDescription>
								{blind.map((a) => a.name).join(", ")}{" "}
								{blind.length === 1 ? "sees" : "see"} nothing until a policy is
								attached, so {blind.length === 1 ? "it is" : "they are"} not
								run.
							</AlertDescription>
						</Alert>
					)}
				</>
			)}
			{creating && <NewAgentDialog onClose={() => setCreating(false)} />}
		</div>
	);
}
