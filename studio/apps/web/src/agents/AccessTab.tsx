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
	type AccessLevel,
	Alert,
	AlertDescription,
	accessRung,
	Button,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Check, EyeOff, Server, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { Named, PlaceTag, SeesNothingTag } from "@/access/parts";
import { accessPaths } from "@/access/paths";
import { Note, PolicyName, TableSection } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { useGraphs } from "@/model/queries";
import { JobPicker } from "./JobPicker";
import { gets, getsTone, ownLlm } from "./parts";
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

	const tools = check.data?.tools ?? [];
	return (
		<div className="flex flex-col gap-4">
			{agent.job?.drafted_for_it && (
				<div className="flex items-center gap-2.5 border border-success bg-success/8 px-3.5 py-2.5">
					<Check className="size-3.5 shrink-0 text-success" aria-hidden />
					<span>
						<b>{agent.job.name}</b> is its job, made from its instructions.
					</span>
					<span className="flex-1" />
					<Button asChild size="sm" variant="outline">
						<Link to={accessPaths.check(agent.id, own?.connection_id)}>
							Check access
						</Link>
					</Button>
				</div>
			)}
			<div className="grid grid-cols-[minmax(0,1fr)_420px] items-start gap-5">
				<div className="flex min-w-0 flex-col gap-4">
					<TableSection
						title="Its job"
						aside={
							<span className="inline-flex items-center gap-3">
								<button
									type="button"
									className="text-muted-foreground hover:underline"
									onClick={() =>
										agent.job &&
										navigate(accessPaths.policy(agent.job.policy_id))
									}
								>
									{agent.job?.name}
								</button>
								<Select value={graph} onValueChange={setPicked}>
									<SelectTrigger aria-label="Graph" className="h-7 w-auto">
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
							</span>
						}
					>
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
										<TableHead className="w-24" />
										<TableHead>What it may see and call</TableHead>
									</TableRow>
								</TableHeader>
								<TableBody>
									<TableRow>
										<TableCell className="align-top font-semibold">
											Models
										</TableCell>
										<TableCell>
											{byLevel(
												check.data.fields.map((f) => [f.target, f.gets]),
											) || "none"}
										</TableCell>
									</TableRow>
									<TableRow>
										<TableCell className="font-semibold">Files</TableCell>
										<TableCell>
											{byLevel(check.data.paths.map((p) => [p.path, p.gets])) ||
												"none"}
										</TableCell>
									</TableRow>
									<TableRow>
										<TableCell className="font-semibold">Tools</TableCell>
										<TableCell>
											{tools.length === 0
												? "none"
												: tools.map((t, i) => (
														<span key={`${t.connection_id}-${t.tool}`}>
															{i > 0 && " · "}
															<span
																className={t.gets ? undefined : "text-warning"}
															>
																{t.tool} {t.gets ? "on" : "off"}
															</span>
														</span>
													))}
										</TableCell>
									</TableRow>
								</TableBody>
							</Table>
						)}
					</TableSection>

					<TableSection
						title="Where it sends"
						aside="a destination's cap can only lower this"
					>
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Sends to</TableHead>
									<TableHead>Cap</TableHead>
									<TableHead />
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
											<Named
												icon={<Server aria-hidden />}
												name={d.name}
												kind={
													d.kind === "mcp"
														? "MCP server"
														: i === 0
															? "LLM provider"
															: "fallback"
												}
												tag={<PlaceTag isPrivate={d.private} />}
											/>
										</TableCell>
										<TableCell>
											{d.cap ? (
												<PolicyName name={d.cap.name} />
											) : (
												<SeesNothingTag />
											)}
										</TableCell>
										<TableCell className={`text-sm ${getsTone(d.gets)}`}>
											lets through {gets(d, agent.job?.name)}
										</TableCell>
									</TableRow>
								))}
							</TableBody>
						</Table>
					</TableSection>

					{refused.length > 0 && (
						<Note icon={<TriangleAlert className="text-warning" />}>
							Its instructions ask for {refused.join(", ")}, which its job has
							off: that step will be refused. Switch it on in the policy, or run
							it and see.
						</Note>
					)}
				</div>
				<JobPicker agent={agent} title="Change policy" />
			</div>
		</div>
	);
}

/** Targets grouped by the level they get, as one line: `a, b Readable · c Hidden · the rest Metadata only`. */
function byLevel(rows: [string, AccessLevel][]): string {
	const groups = new Map<AccessLevel, string[]>();
	for (const [target, level] of rows)
		groups.set(level, [...(groups.get(level) ?? []), target]);
	const most = [...groups.entries()].sort(
		(a, b) => b[1].length - a[1].length,
	)[0];
	const listed = [...groups.entries()]
		.filter(([level]) => groups.size === 1 || level !== most?.[0])
		.map(
			([level, targets]) => `${targets.join(", ")} ${accessRung(level).label}`,
		);
	if (groups.size > 1 && most)
		listed.push(`the rest ${accessRung(most[0]).label}`);
	return listed.join(" · ");
}
