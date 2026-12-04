/**
 * An agent › Access (AGP-4): its job and what it may see and call, where it sends and what each
 * destination's cap lets through, the step its instructions ask for that will be refused, and
 * **Change policy**. With no job it says so and offers a policy to pick. Its job opens in Access.
 *
 * What it may see is the engine's check at its LLM (`GET /api/policies/check`), in the Graph picked here:
 * per field, path and tool, the level it gets and which side limited it. Where it sends is one call
 * (`GET /api/agents/{id}/destinations`): its LLM, its fallback and the MCP servers its job names, each with
 * its cap and what it lets through. A job made from these instructions says so.
 */

import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import {
	AccessLevelBadge,
	Alert,
	AlertDescription,
	Badge,
	PanelBox,
	ResourceChip,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Ban, EyeOff, Server } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { accessPaths } from "@/access/paths";
import { ErrorAlert, Loading } from "@/app/states";
import { useGraphs } from "@/model/queries";
import { JobPicker } from "./JobPicker";
import { gets, JobChip, LIMITED_BY, ownLlm } from "./parts";
import {
	type Agent,
	useCheck,
	useDestinations,
	useFits,
	useLlmChoices,
} from "./queries";

export function AccessTab({ agent }: { agent: Agent }) {
	if (!agent.job)
		return (
			<div className="flex flex-col gap-4">
				<Alert tone="warning">
					<EyeOff aria-hidden />
					<AlertDescription>
						{agent.name} has no job, so it sees nothing: no data, no field
						names, no files, no tools.
					</AlertDescription>
				</Alert>
				<JobPicker agent={agent} />
			</div>
		);
	return <WithJob agent={agent} />;
}

function WithJob({ agent }: { agent: Agent }) {
	const navigate = useNavigate();
	const graphs = useGraphs();
	const [picked, setPicked] = useState<string | null>(null);
	const graph = picked ?? graphs.data?.[0]?.name ?? "";
	const llms = useLlmChoices(agent.id);
	const own = ownLlm(agent, llms.data);
	const destinations = useDestinations(agent.id);
	const check = useCheck(agent.id, own?.connection_id ?? "", graph);
	const fits = useFits(agent.id);
	const refused =
		fits.data?.find((f) => f.policy_id === agent.job?.policy_id)?.refused ?? [];

	return (
		<div className="flex flex-col gap-4">
			<div className="flex flex-wrap items-center gap-3">
				<span className="text-muted-foreground text-sm">Its job</span>
				<JobChip
					job={agent.job}
					onOpen={() =>
						agent.job && navigate(accessPaths.policy(agent.job.policy_id))
					}
				/>
				{agent.job?.drafted_for_it && (
					<span className="text-muted-foreground text-sm">
						made from its instructions
					</span>
				)}
				<span className="flex-1" />
				<Select value={graph} onValueChange={setPicked}>
					<SelectTrigger aria-label="Graph" className="w-56">
						<SelectValue placeholder="Graph" />
					</SelectTrigger>
					<SelectContent>
						{graphs.data?.map((g) => (
							<SelectItem key={g.name} value={g.name}>
								Graph: {g.name}
							</SelectItem>
						))}
					</SelectContent>
				</Select>
			</div>

			{refused.length > 0 && (
				<Alert tone="destructive">
					<Ban aria-hidden />
					<AlertDescription>
						Its instructions ask for {refused.join(", ")}, which its job has
						off: that step will be refused. Switch it on in the policy, or run
						it and see.
					</AlertDescription>
				</Alert>
			)}

			<PanelBox title="What it may see and call" flush>
				{!own ? (
					<p className="p-3 text-muted-foreground text-sm">
						Its LLM is not set up, so there is nothing to check against.
					</p>
				) : check.isPending ? (
					<Loading />
				) : check.isError ? (
					<ErrorAlert error={check.error} />
				) : (
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Field, file or tool</TableHead>
								<TableHead>It gets</TableHead>
								<TableHead>Limited by</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{check.data.fields.map((f) => (
								<TableRow key={`f-${f.target}`}>
									<TableCell className="font-mono">{f.target}</TableCell>
									<TableCell>
										<AccessLevelBadge level={f.gets} size="sm" />
									</TableCell>
									<TableCell className="text-muted-foreground text-sm">
										{f.limited_by ? LIMITED_BY[f.limited_by] : "—"}
									</TableCell>
								</TableRow>
							))}
							{check.data.paths.map((p) => (
								<TableRow key={`p-${p.connection_id}-${p.path}`}>
									<TableCell className="font-mono">{p.path}</TableCell>
									<TableCell>
										<AccessLevelBadge level={p.gets} size="sm" />
									</TableCell>
									<TableCell className="text-muted-foreground text-sm">
										{p.limited_by ? LIMITED_BY[p.limited_by] : "—"}
									</TableCell>
								</TableRow>
							))}
							{check.data.tools.map((t) => (
								<TableRow key={`t-${t.connection_id}-${t.tool}`}>
									<TableCell className="font-mono">{t.tool}</TableCell>
									<TableCell>
										<Badge
											variant="soft"
											size="sm"
											tone={t.gets ? "success" : "muted"}
										>
											{t.gets ? "on" : "off"}
										</Badge>
									</TableCell>
									<TableCell className="text-muted-foreground text-sm">
										{t.limited_by ? LIMITED_BY[t.limited_by] : "—"}
									</TableCell>
								</TableRow>
							))}
							{check.data.fields.length +
								check.data.paths.length +
								check.data.tools.length ===
								0 && (
								<TableRow>
									<TableCell colSpan={3} className="text-muted-foreground">
										Nothing in {graph || "this install"}.
									</TableCell>
								</TableRow>
							)}
						</TableBody>
					</Table>
				)}
			</PanelBox>

			<PanelBox
				title="Where it sends"
				aside={
					<span className="text-muted-foreground text-sm">
						a destination's cap can only lower this
					</span>
				}
				flush
			>
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Sends to</TableHead>
							<TableHead>Cap</TableHead>
							<TableHead>Lets through</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{destinations.isError && (
							<TableRow>
								<TableCell colSpan={3}>
									<ErrorAlert
										error={destinations.error}
										onRetry={() => destinations.refetch()}
									/>
								</TableCell>
							</TableRow>
						)}
						{destinations.data?.map((d, i) => (
							<TableRow key={d.destination_id}>
								<TableCell>
									<ResourceChip
										icon={<Server className="size-3" aria-hidden />}
										name={d.name}
										kind={
											d.kind === "mcp"
												? "MCP server"
												: i === 0
													? "LLM provider"
													: "fallback"
										}
										tag={{
											label: d.private ? "Private" : "Cloud",
											tone: d.private ? "success" : "info",
										}}
									/>
								</TableCell>
								<TableCell>{d.cap?.name ?? "Sees nothing"}</TableCell>
								<TableCell>{gets(d, agent.job?.name)}</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			</PanelBox>

			<JobPicker agent={agent} title="Change policy" />
		</div>
	);
}
