/**
 * Settings › Agents: the person's agents, each with the access policy it runs under and the LLM it runs on. The
 * Agents page opens any of them for editing, runs and skills.
 */
import {
	Badge,
	EmptyState,
	SectionHeader,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Link } from "react-router";
import { JobChip, llmLabel } from "@/agents/parts";
import { agentPaths } from "@/agents/paths";
import { useAgents } from "@/agents/queries";
import { ErrorAlert, Loading } from "@/app/states";

export function AgentsSection() {
	const agents = useAgents();
	return (
		<div className="flex flex-col gap-4">
			<SectionHeader title="Agents" count={agents.data?.length} />
			<p className="text-muted-foreground">
				Your agents, in every Graph. Open one on the{" "}
				<Link to={agentPaths.agents()} className="text-primary hover:underline">
					Agents page
				</Link>{" "}
				to edit its instructions, skills and access, or to run it.
			</p>
			{agents.isPending ? (
				<Loading />
			) : agents.isError ? (
				<ErrorAlert error={agents.error} onRetry={() => agents.refetch()} />
			) : agents.data.length === 0 ? (
				<EmptyState
					title="No agents yet"
					description="An agent is instructions and the LLM it runs on."
				/>
			) : (
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Agent</TableHead>
							<TableHead>Access policy</TableHead>
							<TableHead>LLM</TableHead>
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
								</TableCell>
								<TableCell>
									<JobChip job={a.job} />
								</TableCell>
								<TableCell className="text-muted-foreground">
									{llmLabel(a.connection, a.llm)}
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			)}
		</div>
	);
}
