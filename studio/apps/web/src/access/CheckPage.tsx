/**
 * Access › Check access (AC-7): what one agent gets where it sends. Its job, the destination's cap, and per
 * field, path and tool the stricter of the two, with the side that limited it (a cap limits reading only,
 * so a path the job gives Read and write keeps it); beside it, each allowed field and the runs that used it
 * in 30 days (one never used is access to take back). With no Graph picked, every Graph its job covers.
 *
 * When its runs there were refused since it started sending there (the engine's `since`, `refused_runs_since`
 * and `last_refusal`), the banner says so, with the two fixes, each with its consequence: **Send it to …**
 * changes this agent only (AC-7a, `CheckSendDialog`), **Raise the cap…** changes it for every agent that
 * sends where the cap is attached (AC-7b, `CheckRaiseDialog`). It is offered when the cap refused this agent's
 * runs something a raise would open (the engine's `raise`); otherwise the banner says why it is not.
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
	Button,
	EmptyState,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Bot, EyeOff, Server, TriangleAlert } from "lucide-react";
import { type ComponentProps, type ReactNode, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { LIMITED_BY, ownLlm } from "@/agents/parts";
import { agentPaths } from "@/agents/paths";
import {
	type Agent,
	type Check,
	type LlmChoice,
	useAgents,
	useCheck,
	useLlmChoices,
} from "@/agents/queries";
import { PageHeader, PolicyName, TableSection, when } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { useGraphs } from "@/model/queries";
import { CheckRaiseDialog } from "./CheckRaiseDialog";
import { CheckSendDialog } from "./CheckSendDialog";
import { type Destination, useDestinations } from "./checkQueries";
import { ModeBadge, Named, PlaceTag, SeesNothingTag } from "./parts";
import { accessPaths } from "./paths";
import { usePolicies } from "./queries";
import { blockedWords, list } from "./raising";

type Side = Check["fields"][number]["limited_by"];

/** A muted word before a control in the check's head row: `Check`, `job`, `sends to`, `cap`. */
function Word({ children }: { children: ReactNode }) {
	return <span className="text-muted-foreground text-sm">{children}</span>;
}

const kindOf = (d: Destination | undefined) =>
	d?.category === "tools" ? "MCP server" : "LLM provider";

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
	// The agent's own provider first: one that can't be reached now is missing from the choices.
	const destination =
		params.get("destination") ??
		agent?.connection_id ??
		own?.connection_id ??
		"";
	const graph = params.get("graph") ?? "";
	const check = useCheck(agent ? agentId : "", agent ? destination : "", graph);
	const sentTo = destinations.data?.find((d) => d.id === destination);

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

	const header = (
		<PageHeader
			icon={null}
			title="Check access"
			lead="what an agent gets where it sends: its job, the destination's cap, the stricter"
			actions={
				<Button asChild size="sm" variant="ghost">
					<Link to={accessPaths.activity()}>Activity</Link>
				</Button>
			}
		/>
	);

	if (agents.isPending) return <Loading />;
	if (agents.isError)
		return (
			<div className="flex h-full flex-col bg-card">
				{header}
				<div className="p-6">
					<ErrorAlert error={agents.error} onRetry={() => agents.refetch()} />
				</div>
			</div>
		);

	const c = check.data;
	return (
		<div className="flex h-full flex-col bg-card">
			{header}
			<div className="min-h-0 flex-1 overflow-auto">
				<div className="flex flex-col gap-4 px-6 pt-4 pb-24">
					<div className="flex flex-wrap items-center gap-2.5">
						<Word>Check</Word>
						<Select value={agentId} onValueChange={(v) => set("agent", v)}>
							<SelectTrigger aria-label="Agent" className="h-7 w-auto gap-1.5">
								<SelectValue placeholder="Pick an agent">
									{agent && (
										<Named
											icon={<Bot aria-hidden />}
											name={agent.name}
											kind="agent"
										/>
									)}
								</SelectValue>
							</SelectTrigger>
							<SelectContent>
								{agents.data.map((a) => (
									<SelectItem key={a.id} value={a.id}>
										{a.name}
									</SelectItem>
								))}
							</SelectContent>
						</Select>
						{agent && (
							<>
								<Word>job</Word>
								{agent.job ? (
									<PolicyName
										name={agent.job.name}
										onOpen={() =>
											navigate(accessPaths.policy(agent.job?.policy_id ?? ""))
										}
									/>
								) : (
									<SeesNothingTag />
								)}
							</>
						)}
						<Word>sends to</Word>
						<Select
							value={destination}
							onValueChange={(v) => set("destination", v)}
						>
							<SelectTrigger
								aria-label="Sends to"
								className="h-7 w-auto gap-1.5"
							>
								<SelectValue placeholder="Pick where it sends">
									{sentTo && (
										<Named
											icon={<Server aria-hidden />}
											name={sentTo.name}
											kind={kindOf(sentTo)}
											tag={c && <PlaceTag isPrivate={c.private} />}
										/>
									)}
								</SelectValue>
							</SelectTrigger>
							<SelectContent>
								{destinations.data?.map((d) => (
									<SelectItem key={d.id} value={d.id}>
										{d.name}
										<span className="text-muted-foreground">
											{" "}
											· {kindOf(d)}
										</span>
									</SelectItem>
								))}
							</SelectContent>
						</Select>
						{c && (
							<>
								<Word>cap</Word>
								{c.cap ? (
									<CapName destination={destination} cap={c.cap} />
								) : (
									<SeesNothingTag />
								)}
							</>
						)}
						<span className="flex-1" />
						<Select
							value={graph || "all"}
							onValueChange={(v) => set("graph", v)}
						>
							<SelectTrigger aria-label="Graph" className="h-7 w-auto">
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
					) : check.isPending ? (
						<Loading />
					) : check.isError ? (
						<ErrorAlert error={check.error} onRetry={() => check.refetch()} />
					) : (
						<Checked
							agent={agent}
							check={check.data}
							destination={destination}
							destinations={destinations.data ?? []}
							graph={graph}
							choices={llms.data}
							onMoved={(to) => set("destination", to)}
						/>
					)}
				</div>
			</div>
		</div>
	);
}

/** The destination's cap by name; opens the policy attached there as its cap. */
function CapName({ destination, cap }: { destination: string; cap: string }) {
	const navigate = useNavigate();
	const policies = usePolicies();
	const policy = policies.data?.find((p) =>
		p.attached.some((a) => a.kind === "cap" && a.connection_id === destination),
	);
	return (
		<PolicyName
			name={cap}
			onOpen={
				policy ? () => navigate(accessPaths.policy(policy.id)) : undefined
			}
		/>
	);
}

/** One level, as the board's tables show it: the badge, or a muted dash when there is none. */
function Level({
	level,
}: {
	level: ComponentProps<typeof AccessLevelBadge>["level"] | null | undefined;
}) {
	return level ? (
		<AccessLevelBadge level={level} />
	) : (
		<span className="text-muted-foreground text-sm">—</span>
	);
}

function Checked({
	agent,
	check: c,
	destination,
	destinations,
	graph,
	choices,
	onMoved,
}: {
	agent: Agent;
	check: Check;
	destination: string;
	destinations: Destination[];
	graph: string;
	choices: LlmChoice[] | undefined;
	onMoved: (destination: string) => void;
}) {
	const policies = usePolicies();
	const [fix, setFix] = useState<"send" | "raise" | null>(null);

	const capPolicy = policies.data?.find((p) =>
		p.attached.some((a) => a.kind === "cap" && a.connection_id === destination),
	);
	const capped =
		capPolicy?.attached.filter((a) => a.kind === "cap").map((a) => a.name) ??
		[];
	const alt = elsewhere(choices, destination);
	const { fields = [], paths = [], closed = [], blocked = [] } = c.raise;
	const canRaise =
		!!capPolicy && !capPolicy.builtin && fields.length + paths.length > 0;
	const toolServer = (id: string) =>
		destinations.find((d) => d.id === id)?.name ?? "";

	/** Who limited a row: the destination for its cap (in warning), else the side in words, else a dash. */
	const limitedBy = (side: Side) =>
		side === "cap" ? (
			<span className="text-warning">{c.destination}</span>
		) : (
			<span className="text-muted-foreground text-sm">
				{side ? LIMITED_BY[side] : "—"}
			</span>
		);
	// `airport.city`, as the board names a field; its model when two models share the name, its Graph when the
	// job covers more than one.
	const graphs = new Set(c.fields.map((f) => f.graph));
	const shortOf = (target: string) =>
		target.split(".").slice(1).join(".") || target;
	const shorts = c.fields.map((f) => `${f.graph} ${shortOf(f.target)}`);
	const fieldName = (f: Check["fields"][number]) => {
		const short = shortOf(f.target);
		const twice = shorts.filter((x) => x === `${f.graph} ${short}`).length > 1;
		const name = twice ? f.target : short;
		return graph || graphs.size < 2 ? name : `${f.graph} › ${name}`;
	};
	const muted = (text: string, cols: number) => (
		<TableRow>
			<TableCell colSpan={cols} className="text-muted-foreground text-sm">
				{text}
			</TableCell>
		</TableRow>
	);

	return (
		<>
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
					<div
						role="alert"
						className="flex flex-col gap-2.5 border border-destructive bg-destructive/8 px-3.5 py-3"
					>
						<span className="flex items-center gap-2.5">
							<TriangleAlert
								className="size-3.5 shrink-0 text-destructive"
								aria-hidden
							/>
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
						</span>
						{(alt || capPolicy) && (
							<div className="grid grid-cols-[auto_1fr] items-center gap-x-3 gap-y-2 pl-6">
								{alt && (
									<>
										<Button size="sm" onClick={() => setFix("send")}>
											Send it to {alt.connection}
										</Button>
										<span className="text-muted-foreground text-sm">
											changes this agent only. No policy changes.
										</span>
									</>
								)}
								{canRaise && (
									<>
										<Button
											size="sm"
											variant="outline"
											className="justify-self-start"
											onClick={() => setFix("raise")}
										>
											Raise {c.cap}…
										</Button>
										<span className="text-muted-foreground text-sm">
											changes the cap for every agent that sends to{" "}
											{list(capped, "or")}.
										</span>
									</>
								)}
								{capPolicy && !canRaise && (
									<span className="col-span-2 text-muted-foreground text-sm">
										{capPolicy.builtin ? (
											`${c.cap} can't be raised: it is the install's, and no one can change it.`
										) : blocked.length > 0 ? (
											`Raising ${c.cap} would not open it: ${blocked.map(blockedWords).join(" ")}`
										) : closed.length > 0 ? (
											<>
												Raising {c.cap} would not open it: {c.cap} keeps{" "}
												<span className="font-mono">
													{list(closed.map((p) => p.path))}
												</span>{" "}
												at None, and None always wins.
											</>
										) : (
											`There is nothing to raise in ${c.cap}: no run on record was refused by it at something it still holds back.`
										)}
									</span>
								)}
							</div>
						)}
					</div>
				)
			)}

			<div className="grid grid-cols-[minmax(0,1fr)_440px] items-start gap-5">
				<div className="flex min-w-0 flex-col gap-4">
					<TableSection title="Models">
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
										<TableCell className="font-mono">{fieldName(f)}</TableCell>
										<TableCell>
											<Level level={f.job} />
										</TableCell>
										<TableCell>
											<Level level={f.cap} />
										</TableCell>
										<TableCell>
											<Level level={f.gets} />
										</TableCell>
										<TableCell>{limitedBy(f.limited_by)}</TableCell>
									</TableRow>
								))}
								{c.fields.length === 0 &&
									muted(
										graph
											? `No field in ${graph}.`
											: "Its job covers no Graph's models.",
										5,
									)}
							</TableBody>
						</Table>
					</TableSection>
					<TableSection title="Files">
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
											<Level level={p.job} />
										</TableCell>
										<TableCell>
											{p.job === "read_write" ? (
												<span className="text-muted-foreground text-sm">
													caps reading only
												</span>
											) : (
												<Level level={p.cap} />
											)}
										</TableCell>
										<TableCell>
											<Level level={p.gets} />
										</TableCell>
										<TableCell>
											{p.job === "read_write" ? (
												<span className="text-muted-foreground text-sm">
													writing is the agent's alone
												</span>
											) : (
												limitedBy(p.limited_by)
											)}
										</TableCell>
									</TableRow>
								))}
								{c.paths.length === 0 && muted("Neither names a file path.", 5)}
							</TableBody>
						</Table>
					</TableSection>
					<TableSection title="Tools">
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Tool</TableHead>
									<TableHead>Mode</TableHead>
								</TableRow>
							</TableHeader>
							<TableBody>
								{c.tools.map((t) => (
									<TableRow key={`${t.connection_id}-${t.tool}`}>
										<TableCell className="font-mono">
											{t.connection_id ? toolServer(t.connection_id) : "Invana"}{" "}
											› {t.tool}
										</TableCell>
										<TableCell>
											<span className="flex items-center gap-1.5">
												<ModeBadge mode={t.gets} />
												{t.limited_by && (
													<span className="text-muted-foreground text-sm">
														{t.limited_by === "job"
															? `in ${c.job}`
															: t.limited_by === "cap"
																? `capped by ${c.cap}`
																: "off in Settings"}
													</span>
												)}
											</span>
										</TableCell>
									</TableRow>
								))}
								{c.tools.length === 0 && muted("Its job names no tool.", 2)}
							</TableBody>
						</Table>
					</TableSection>
				</div>
				<TableSection
					title="Allowed vs used"
					aside="from Activity; the engine counts what each run was sent"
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
								.filter((f) => f.gets !== "hidden" && f.gets !== "sealed")
								.map((f) => (
									<TableRow key={`${f.graph}-${f.target}`}>
										<TableCell className="font-mono">{fieldName(f)}</TableCell>
										<TableCell>
											{f.used > 0 ? (
												`${f.used.toLocaleString()} ${f.used === 1 ? "run" : "runs"}`
											) : (
												<span className="text-sm">
													<span className="text-muted-foreground">never</span>{" "}
													{agent.job ? (
														<Link
															to={accessPaths.policy(agent.job.policy_id)}
															className="text-warning hover:underline"
														>
															· take it back?
														</Link>
													) : (
														<span className="text-warning">
															· take it back?
														</span>
													)}
												</span>
											)}
										</TableCell>
									</TableRow>
								))}
							{c.fields.every(
								(f) => f.gets === "hidden" || f.gets === "sealed",
							) && muted("Nothing is allowed here.", 2)}
						</TableBody>
					</Table>
				</TableSection>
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
					change={c.raise}
					agent={agent}
					alt={alt}
					onClose={() => setFix(null)}
					onSendInstead={() => setFix("send")}
				/>
			)}
		</>
	);
}
