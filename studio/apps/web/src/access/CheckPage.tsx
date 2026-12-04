/**
 * Access › Check access (AC-7): what one agent gets where it sends. Its job, the destination's cap, and per
 * field, path and tool the stricter of the two, with the side that limited it (a cap limits reading only,
 * so a path the job gives Read and write keeps it); beside it, each allowed field and the runs that used it
 * in 30 days (one never used is access to take back). With no Graph picked, every Graph its job covers.
 *
 * When its runs there were refused since it started sending there (the engine's `since`, `refused_runs_since`
 * and `last_refusal`), the banner says so, with the two fixes, each with its consequence: **Send it to …**
 * changes this agent only (AC-7a, `CheckSendDialog`), **Raise the cap…** changes it for every agent that
 * sends where the cap is attached (AC-7b, `CheckRaiseDialog`).
 *
 * The agent, the destination and the Graph live in the address (`agent`, `destination`, `graph`); with
 * none, the person's first agent at the LLM it runs on. The check is the engine's
 * (`GET /api/policies/check`); this page only formats it.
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
	Button,
	EmptyState,
	PanelBox,
	ResourceChip,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Ban, EyeOff, Shield } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { JobChip, LIMITED_BY, ownLlm } from "@/agents/parts";
import { agentPaths } from "@/agents/paths";
import {
	type Agent,
	type Check,
	type LlmChoice,
	useAgents,
	useCheck,
	useLlmChoices,
} from "@/agents/queries";
import { PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { useGraphs } from "@/model/queries";
import { CheckRaiseDialog } from "./CheckRaiseDialog";
import { CheckSendDialog } from "./CheckSendDialog";
import { type Destination, useDestinations } from "./checkQueries";
import { when } from "./parts";
import { accessPaths } from "./paths";
import { usePolicies } from "./queries";

type Side = Check["fields"][number]["limited_by"];

/** A small labelled control in the check's head row. */
function Slot({ label, children }: { label: string; children: ReactNode }) {
	return (
		<span className="inline-flex items-center gap-2">
			<span className="text-muted-foreground text-sm">{label}</span>
			{children}
		</span>
	);
}

/** The best other LLM to send the agent to: one where it gets all of its job, Private first. */
function elsewhere(
	choices: LlmChoice[] | undefined,
	destination: string,
): LlmChoice | undefined {
	const offered = (choices ?? []).filter(
		(c) => c.tools && c.gets === "all" && c.connection_id !== destination,
	);
	return offered.find((c) => c.private) ?? offered[0];
}

export function CheckPage() {
	const navigate = useNavigate();
	const [params, setParams] = useSearchParams();
	const agents = useAgents();
	const graphs = useGraphs();
	const destinations = useDestinations();
	const agentId = params.get("agent") ?? agents.data?.[0]?.id ?? "";
	const agent = agents.data?.find((a) => a.id === agentId);
	const llms = useLlmChoices(agentId || undefined);
	const own = agent ? ownLlm(agent, llms.data) : undefined;
	const destination = params.get("destination") ?? own?.connection_id ?? "";
	const graph = params.get("graph") ?? "";

	/** Change what is checked; a new agent starts at the LLM it runs on; Graph "all" clears the Graph. */
	const set = (key: "agent" | "destination" | "graph", value: string) =>
		setParams(
			(now) => {
				const next = new URLSearchParams(now);
				if (key === "graph" && value === "all") next.delete(key);
				else next.set(key, value);
				if (key === "agent") next.delete("destination");
				return next;
			},
			{ replace: true },
		);

	if (agents.isPending) return <Loading />;
	if (agents.isError)
		return (
			<div className="p-6">
				<ErrorAlert error={agents.error} onRetry={() => agents.refetch()} />
			</div>
		);

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Check access"
				lead="what an agent gets where it sends: its job, the destination's cap, the stricter"
				actions={
					<Button asChild size="sm" variant="outline">
						<Link to={accessPaths.activity()}>Activity</Link>
					</Button>
				}
			/>
			<div className="flex flex-wrap items-center gap-x-4 gap-y-2">
				<Slot label="Check">
					<Select value={agentId} onValueChange={(v) => set("agent", v)}>
						<SelectTrigger aria-label="Agent" className="w-56">
							<SelectValue placeholder="Pick an agent" />
						</SelectTrigger>
						<SelectContent>
							{agents.data.map((a) => (
								<SelectItem key={a.id} value={a.id}>
									{a.name}
								</SelectItem>
							))}
						</SelectContent>
					</Select>
				</Slot>
				{agent && (
					<Slot label="job">
						<JobChip
							job={agent.job}
							onOpen={
								agent.job
									? () =>
											navigate(accessPaths.policy(agent.job?.policy_id ?? ""))
									: undefined
							}
						/>
					</Slot>
				)}
				<Slot label="sends to">
					<Select
						value={destination}
						onValueChange={(v) => set("destination", v)}
					>
						<SelectTrigger aria-label="Sends to" className="w-64">
							<SelectValue placeholder="Pick where it sends" />
						</SelectTrigger>
						<SelectContent>
							{destinations.data?.map((d) => (
								<SelectItem key={d.id} value={d.id}>
									{d.name}
									<span className="text-muted-foreground">
										{" "}
										· {d.category === "tools" ? "MCP server" : "LLM provider"}
									</span>
								</SelectItem>
							))}
						</SelectContent>
					</Select>
				</Slot>
				<span className="flex-1" />
				<Select value={graph || "all"} onValueChange={(v) => set("graph", v)}>
					<SelectTrigger aria-label="Graph" className="w-56">
						<SelectValue placeholder="Graph" />
					</SelectTrigger>
					<SelectContent>
						<SelectItem value="all">Graph: All its job covers</SelectItem>
						{graphs.data?.map((g) => (
							<SelectItem key={g.name} value={g.name}>
								Graph: {g.name}
							</SelectItem>
						))}
					</SelectContent>
				</Select>
			</div>
			{!agent ? (
				<EmptyState
					title="No agent to check"
					description="Make an agent in Agents, then check what it gets where it sends."
				/>
			) : !destination ? (
				<EmptyState
					title="Pick where it sends"
					description="An LLM provider or an MCP server: what the agent gets there is its job, lowered by the cap."
				/>
			) : (
				<Checked
					agent={agent}
					destination={destination}
					destinations={destinations.data ?? []}
					graph={graph}
					choices={llms.data}
					onMoved={(to) => set("destination", to)}
				/>
			)}
		</div>
	);
}

function Checked({
	agent,
	destination,
	destinations,
	graph,
	choices,
	onMoved,
}: {
	agent: Agent;
	destination: string;
	destinations: Destination[];
	graph: string;
	choices: LlmChoice[] | undefined;
	onMoved: (destination: string) => void;
}) {
	const navigate = useNavigate();
	const check = useCheck(agent.id, destination, graph);
	const policies = usePolicies();
	const [fix, setFix] = useState<"send" | "raise" | null>(null);

	if (check.isPending) return <Loading />;
	if (check.isError)
		return <ErrorAlert error={check.error} onRetry={() => check.refetch()} />;
	const c = check.data;

	const capPolicy = policies.data?.find((p) =>
		p.attached.some((a) => a.kind === "cap" && a.connection_id === destination),
	);
	const capped =
		capPolicy?.attached.filter((a) => a.kind === "cap").map((a) => a.name) ??
		[];
	const alt = elsewhere(choices, destination);
	const capHolds = [...c.fields, ...c.paths, ...c.tools].some(
		(r) => r.limited_by === "cap",
	);
	const canRaise = !!capPolicy && !capPolicy.builtin && capHolds;
	const toolServer = (id: string) =>
		destinations.find((d) => d.id === id)?.name ?? "";

	/** Who limited a row: the destination for its cap, else the side in words. */
	const limitedBy = (side: Side) =>
		side === "cap" ? c.destination : side ? LIMITED_BY[side] : "—";

	return (
		<>
			<div className="flex flex-wrap items-center gap-x-4 gap-y-2">
				<Slot label="at">
					<ResourceChip
						name={c.destination}
						kind={
							destinations.find((d) => d.id === destination)?.category ===
							"tools"
								? "MCP server"
								: "LLM provider"
						}
						tag={{
							label: c.private ? "Private" : "Cloud",
							tone: c.private ? "success" : "info",
						}}
					/>
				</Slot>
				<Slot label="cap">
					{c.cap ? (
						<ResourceChip
							icon={<Shield className="size-3" aria-hidden />}
							name={c.cap}
							kind="cap"
							onOpen={
								capPolicy
									? () => navigate(accessPaths.policy(capPolicy.id))
									: undefined
							}
						/>
					) : (
						<Badge variant="soft" size="sm" tone="warning">
							<EyeOff aria-hidden />
							Sees nothing
						</Badge>
					)}
				</Slot>
			</div>

			{!c.job ? (
				<Alert tone="warning">
					<EyeOff aria-hidden />
					<AlertDescription>
						{c.agent} has no job, so it sees nothing anywhere: no data, no field
						names, no files, no tools.{" "}
						<Link
							to={agentPaths.agent(agent.id, "access")}
							className="underline"
						>
							Pick its job
						</Link>
					</AlertDescription>
				</Alert>
			) : !c.cap ? (
				<Alert tone="warning">
					<EyeOff aria-hidden />
					<AlertDescription>
						{c.destination} has no cap, so nothing is sent there. Attach a
						policy to it as its cap in{" "}
						<Link to={accessPaths.policies()} className="underline">
							Policies
						</Link>
						.
					</AlertDescription>
				</Alert>
			) : (
				c.refused_runs_since > 0 && (
					<Alert tone="destructive">
						<Ban aria-hidden />
						<AlertDescription className="flex flex-col gap-2">
							<span>
								<b>This agent can't do its job here.</b>{" "}
								{c.since &&
									`Since ${when(c.since)} it sends to ${c.destination}; `}
								{c.cap} holds back what {c.job} needs there, so{" "}
								{c.refused_runs_since}{" "}
								{c.refused_runs_since === 1 ? "run" : "runs"} since then{" "}
								{c.refused_runs_since === 1 ? "was" : "were"} refused
								{c.last_refusal?.target ? ` at ${c.last_refusal.target}` : ""}.
							</span>
							<span className="flex flex-wrap items-center gap-x-3 gap-y-2">
								{alt && (
									<>
										<Button size="sm" onClick={() => setFix("send")}>
											Send it to {alt.connection}
										</Button>
										<span className="text-sm">
											changes this agent only. No policy changes.
										</span>
									</>
								)}
								{canRaise && (
									<>
										<Button
											size="sm"
											variant="outline"
											onClick={() => setFix("raise")}
										>
											Raise {c.cap}…
										</Button>
										<span className="text-sm">
											changes the cap for every agent that sends to{" "}
											{capped.join(", ")}.
										</span>
									</>
								)}
							</span>
						</AlertDescription>
					</Alert>
				)
			)}

			<div className="grid items-start gap-4 xl:grid-cols-[2fr_1fr]">
				<div className="flex flex-col gap-4">
					<PanelBox title="Models" flush>
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Field</TableHead>
									<TableHead>{c.job ?? "Its job"}</TableHead>
									<TableHead>{c.cap ?? "The cap"}</TableHead>
									<TableHead>It gets</TableHead>
									<TableHead>Limited by</TableHead>
								</TableRow>
							</TableHeader>
							<TableBody>
								{c.fields.map((f) => (
									<TableRow key={`${f.graph}-${f.target}`}>
										<TableCell className="font-mono">
											{graph ? f.target : `${f.graph} › ${f.target}`}
										</TableCell>
										<TableCell>
											<AccessLevelBadge level={f.job} />
										</TableCell>
										<TableCell>
											<AccessLevelBadge level={f.cap} />
										</TableCell>
										<TableCell>
											<AccessLevelBadge level={f.gets} />
										</TableCell>
										<TableCell className="text-muted-foreground">
											{limitedBy(f.limited_by)}
										</TableCell>
									</TableRow>
								))}
								{c.fields.length === 0 && (
									<TableRow>
										<TableCell colSpan={5} className="text-muted-foreground">
											{graph
												? `No field in ${graph}.`
												: "Its job covers no Graph's models."}
										</TableCell>
									</TableRow>
								)}
							</TableBody>
						</Table>
					</PanelBox>
					<PanelBox title="Files" flush>
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Path</TableHead>
									<TableHead>{c.job ?? "Its job"}</TableHead>
									<TableHead>{c.cap ?? "The cap"}</TableHead>
									<TableHead>It gets</TableHead>
									<TableHead>Limited by</TableHead>
								</TableRow>
							</TableHeader>
							<TableBody>
								{c.paths.map((p) => (
									<TableRow key={`${p.connection_id}-${p.path}`}>
										<TableCell className="font-mono">{p.path}</TableCell>
										<TableCell>
											<AccessLevelBadge level={p.job} />
										</TableCell>
										<TableCell>
											{p.job === "read_write" ? (
												<span className="text-muted-foreground text-sm">
													caps reading only
												</span>
											) : (
												<AccessLevelBadge level={p.cap} />
											)}
										</TableCell>
										<TableCell>
											<AccessLevelBadge level={p.gets} />
										</TableCell>
										<TableCell className="text-muted-foreground">
											{p.job === "read_write"
												? "writing is the agent's alone"
												: limitedBy(p.limited_by)}
										</TableCell>
									</TableRow>
								))}
								{c.paths.length === 0 && (
									<TableRow>
										<TableCell colSpan={5} className="text-muted-foreground">
											Neither names a file path.
										</TableCell>
									</TableRow>
								)}
							</TableBody>
						</Table>
					</PanelBox>
					<PanelBox title="Tools" flush>
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Tool</TableHead>
									<TableHead>May call</TableHead>
								</TableRow>
							</TableHeader>
							<TableBody>
								{c.tools.map((t) => (
									<TableRow key={`${t.connection_id}-${t.tool}`}>
										<TableCell className="font-mono">
											{toolServer(t.connection_id)} › {t.tool}
										</TableCell>
										<TableCell>
											{t.gets
												? "yes"
												: `no · ${
														t.limited_by === "job"
															? `not in ${c.job}`
															: t.limited_by === "cap"
																? `capped by ${c.cap}`
																: "off in settings"
													}`}
										</TableCell>
									</TableRow>
								))}
								{c.tools.length === 0 && (
									<TableRow>
										<TableCell colSpan={2} className="text-muted-foreground">
											Its job names no tool.
										</TableCell>
									</TableRow>
								)}
							</TableBody>
						</Table>
					</PanelBox>
				</div>
				<PanelBox
					title="Allowed vs used"
					aside={
						<span className="text-muted-foreground text-sm">
							runs that carried it, from Activity
						</span>
					}
					flush
				>
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Allowed</TableHead>
								<TableHead>Used · 30 days</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{c.fields
								.filter((f) => f.gets !== "hidden")
								.map((f) => (
									<TableRow key={`${f.graph}-${f.target}`}>
										<TableCell className="font-mono">
											{graph ? f.target : `${f.graph} › ${f.target}`}
										</TableCell>
										<TableCell>
											{f.used > 0 ? (
												`${f.used.toLocaleString()} ${f.used === 1 ? "run" : "runs"}`
											) : (
												<span>
													never ·{" "}
													{agent.job ? (
														<Link
															to={accessPaths.policy(agent.job.policy_id)}
															className="underline"
														>
															take it back?
														</Link>
													) : (
														"take it back?"
													)}
												</span>
											)}
										</TableCell>
									</TableRow>
								))}
							{c.fields.every((f) => f.gets === "hidden") && (
								<TableRow>
									<TableCell colSpan={2} className="text-muted-foreground">
										Nothing is allowed here.
									</TableCell>
								</TableRow>
							)}
						</TableBody>
					</Table>
				</PanelBox>
			</div>

			{fix === "send" && alt && (
				<CheckSendDialog
					agent={agent}
					job={c.job}
					to={alt}
					onClose={() => setFix(null)}
					onSent={() => {
						setFix(null);
						onMoved(alt.connection_id);
					}}
				/>
			)}
			{fix === "raise" && capPolicy && (
				<CheckRaiseDialog
					cap={capPolicy}
					check={c}
					agent={agent.id}
					alt={alt}
					onClose={() => setFix(null)}
					onSendInstead={() => setFix("send")}
				/>
			)}
		</>
	);
}
