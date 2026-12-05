/**
 * Access › Overview: the map of the person's agents, their jobs, the models, files and tools they reach,
 * the caps and the destinations, read left to right in five lanes. One node selected lights its path and
 * opens its card beside the map.
 *
 * | Part | Shows |
 * |---|---|
 * | header | **New policy** |
 * | Graph | All or one Graph (`?graph=`): the policies with a model there and their agents; every destination stays |
 * | chips | All · Writes · Cloud · Sees nothing · Blocked (`?show=`): the agents a chip names, and what they reach and send to |
 * | map | `LaneMapApp` from the overview (`overviewMap`), each edge type in its token colour, the legend under it |
 * | card | the selected agent (its story: since when it sends there, the runs refused since and the last refusal), policy, destination, model (each field a policy gives, at its level), path or tool; **Check access**, **Open policy** |
 *
 * Every figure is the engine's (`GET /api/policies/overview`); the page only lays it out.
 */

import { LaneMapApp, type LaneMapLegendKey } from "@invana/canvas-ui";
import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import { type EdgeStyle, readCssColor } from "@invana/graph";
import { dataVar } from "@invana/styling/color";
import { useTheme } from "@invana/themes";
import {
	AccessLevelBadge,
	Badge,
	Button,
	EmptyState,
	Eyebrow,
	linkVariants,
	PropertyList,
	PropertyRow,
	SegmentedControl,
} from "@invana/ui";
import {
	type ReactNode,
	useCallback,
	useEffect,
	useMemo,
	useState,
} from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { agentPaths } from "@/agents/paths";
import { PageHeader, PolicyName, when } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { useConnections } from "@/connections/queries";
import { useGraphs } from "@/model/queries";
import { refusalWords } from "./ActivityHeader";
import {
	CHIPS,
	type Chip,
	LANES,
	nodeId,
	overviewMap,
	parseNodeId,
	pathOf,
} from "./overviewMap";
import { AgentChip, DestinationChip, KIND, modelLabel } from "./parts";
import { accessPaths } from "./paths";
import { type Overview, useOverview } from "./queries";

const LEGEND: LaneMapLegendKey[] = [
	{ type: "read", label: "Read" },
	{ type: "read_write", label: "Read and write" },
	{ type: "none", label: "None / blocked" },
	{ type: "model", label: "Model fields" },
	{ type: "tool", label: "May call" },
	{ type: "sends", label: "Sends to" },
	{ type: "cap", label: "Caps" },
];

/** Each edge type's look, its colour read off the page's tokens; read again when the theme changes. */
function useEdgeTypes(): Record<string, Partial<EdgeStyle>> | null {
	const { theme, variantId, isDark, accent } = useTheme();
	const [types, setTypes] = useState<Record<string, Partial<EdgeStyle>> | null>(
		null,
	);
	// biome-ignore lint/correctness/useExhaustiveDependencies: the theme keys say when the tokens change.
	useEffect(() => {
		// One frame on, so the new theme's tokens are on the page.
		const frame = requestAnimationFrame(() => {
			const read = (token: string) => readCssColor(token) ?? 0x8a8f98;
			const muted = read("var(--color-muted-foreground)");
			const blocked = read("var(--color-destructive)");
			setTypes({
				job: { strokeColor: read(dataVar(1)), strokeWidth: 1.25 },
				model: { strokeColor: muted, strokeWidth: 1.25 },
				read: { strokeColor: read("var(--color-info)"), strokeWidth: 1.25 },
				read_write: {
					strokeColor: read("var(--color-warning)"),
					strokeWidth: 2,
				},
				none: { strokeColor: blocked, strokeWidth: 2, strokeDashArray: [5, 4] },
				tool: { strokeColor: read(dataVar(7)), strokeWidth: 1.25 },
				sends: { strokeColor: muted, strokeWidth: 1, strokeDashArray: [2, 4] },
				sends_blocked: {
					strokeColor: blocked,
					strokeWidth: 2,
					strokeDashArray: [2, 4],
				},
				cap: { strokeColor: read(dataVar(6)), strokeWidth: 1.25 },
			});
		});
		return () => cancelAnimationFrame(frame);
	}, [theme, variantId, isDark, accent]);
	return types;
}

export function OverviewPage() {
	const [params, setParams] = useSearchParams();
	const chip = (params.get("show") ?? "all") as Chip;
	const graph = params.get("graph") ?? "";
	const overview = useOverview(graph);
	const graphs = useGraphs();
	const connections = useConnections();
	const edgeTypes = useEdgeTypes();
	const [selected, setSelected] = useState<string | null>(null);

	const map = useMemo(() => {
		if (!overview.data) return null;
		const names = new Map(
			(connections.data ?? []).map((c) => [c.id, c.name] as const),
		);
		return overviewMap(overview.data, chip, (id) => names.get(id));
	}, [overview.data, connections.data, chip]);
	const path = useCallback(
		(id: string) => (map ? pathOf(map, id) : [id]),
		[map],
	);
	// A selection the chip took off the map closes its card.
	const shown =
		selected && map?.nodes.some((n) => n.id === selected) ? selected : null;

	const pick = (key: "show" | "graph", value: string) => {
		const next = new URLSearchParams(params);
		if (value && value !== "all") next.set(key, value);
		else next.delete(key);
		setParams(next, { replace: true });
	};

	return (
		<div className="flex h-full flex-col bg-card">
			<PageHeader
				icon={null}
				title="Access"
				lead={`how agents, policies, your data and destinations connect · ${graph || "every Graph"}`}
				actions={
					<Button asChild size="sm">
						<Link to={accessPaths.newPolicy()}>New policy</Link>
					</Button>
				}
			/>
			<div className="flex min-h-0 flex-1">
				<section
					aria-label="Access map"
					className="relative min-h-0 min-w-0 flex-1 bg-background"
				>
					<div className="absolute top-3.5 left-4 z-10 flex items-center gap-1 rounded-control border bg-popover p-1 text-sm">
						<SegmentedControl
							size="xs"
							aria-label="Show"
							value={chip}
							onValueChange={(v) => pick("show", v)}
							options={CHIPS}
						/>
						<span aria-hidden className="mx-1 h-4.5 w-px bg-border" />
						<Select
							value={graph || "all"}
							onValueChange={(v) => pick("graph", v === "all" ? "" : v)}
						>
							<SelectTrigger aria-label="Graph" className="h-7 w-auto gap-1.5">
								<SelectValue />
							</SelectTrigger>
							<SelectContent>
								<SelectItem value="all">Graph: All</SelectItem>
								{(graphs.data ?? []).map((g) => (
									<SelectItem key={g.name} value={g.name}>
										Graph: {g.name}
									</SelectItem>
								))}
							</SelectContent>
						</Select>
					</div>
					{overview.isPending || !edgeTypes ? (
						<Loading />
					) : overview.isError ? (
						<div className="p-6 pt-16">
							<ErrorAlert
								error={overview.error}
								onRetry={() => overview.refetch()}
							/>
						</div>
					) : !map || map.nodes.length === 0 ? (
						<div className="p-6 pt-16">
							<EmptyState
								title={chip === "all" ? "Nothing to map yet" : "Nothing here"}
								description={
									chip === "all"
										? "Add an agent or an LLM provider and its policies show up here."
										: "No agent matches this chip."
								}
							/>
						</div>
					) : (
						<div className="absolute inset-0 pt-14">
							<LaneMapApp
								lanes={LANES}
								nodes={map.nodes}
								edges={map.edges}
								edgeTypes={edgeTypes}
								legend={LEGEND}
								selectedId={shown}
								onSelect={setSelected}
								pathOf={path}
								laneColor={readCssColor("var(--color-muted-foreground)")}
								theme="tokens"
							/>
						</div>
					)}
				</section>
				<aside className="flex w-[340px] shrink-0 flex-col gap-3.5 overflow-auto border-l bg-card p-4">
					<Eyebrow>Selected</Eyebrow>
					{shown && overview.data ? (
						<SelectedCard overview={overview.data} id={shown} />
					) : (
						<span className="text-muted-foreground text-sm">Nothing yet.</span>
					)}
					<span className="mt-auto text-muted-foreground text-sm">
						Click a node: an agent shows its path, a policy what it reaches and
						who uses it, a destination everything sent to it.
					</span>
				</aside>
			</div>
		</div>
	);
}

/** The selected node's card body, in the column beside the map: its chip, then what it is. */
function Selected({
	title,
	children,
}: {
	title: ReactNode;
	aside?: ReactNode;
	children: ReactNode;
}) {
	return (
		<div className="flex flex-col gap-3.5">
			<div>{title}</div>
			{children}
		</div>
	);
}

/** What a policy reaches: each model at its level with the fields it gives, each path at its access, each tool on or off. */
function Reaches({ policy }: { policy: Overview["policies"][number] }) {
	const rows: ReactNode[] = [
		...policy.models.map((m) => (
			<li key={`m-${m.graph}-${m.model}`} className="flex items-center gap-2">
				<span className="truncate">
					{modelLabel(m.graph, m.model)} · {m.field_count}{" "}
					{m.field_count === 1 ? "field" : "fields"}
				</span>
				<AccessLevelBadge level={m.level} />
			</li>
		)),
		...policy.paths.map((p) => (
			<li
				key={`p-${p.connection_id}-${p.path}`}
				className="flex items-center gap-2"
			>
				<span className="truncate font-mono">{p.path}</span>
				<AccessLevelBadge level={p.access} />
			</li>
		)),
		...policy.tools.map((t) => (
			<li
				key={`t-${t.connection_id}-${t.tool}`}
				className="flex items-center gap-2"
			>
				<span className="truncate font-mono">{t.tool}</span>
				<Badge variant="soft" size="xs" tone={t.on ? "success" : "muted"}>
					{t.on ? "on" : "off"}
				</Badge>
			</li>
		)),
	];
	return rows.length ? (
		<ul className="flex flex-col gap-1">{rows}</ul>
	) : (
		<span className="text-muted-foreground">Nothing</span>
	);
}

/** The card beside the map for the selected node, by its kind. */
function SelectedCard({ overview, id }: { overview: Overview; id: string }) {
	const navigate = useNavigate();
	const ref = parseNodeId(id);
	if (!ref) return null;
	const policy = (pid: string | null | undefined) =>
		overview.policies.find((p) => p.id === pid);
	const destination = (did: string) =>
		overview.destinations.find((d) => d.id === did);
	const openPolicy = (pid: string) => () => navigate(accessPaths.policy(pid));

	if (ref.kind === "agent") {
		const agent = overview.agents.find((a) => a.id === ref.id);
		if (!agent) return null;
		const job = policy(agent.job_id);
		const llm = agent.sends_to[0];
		const since = llm?.since ? when(llm.since) : null;
		const llmName = llm ? destination(llm.destination_id)?.name : undefined;
		const last = agent.last_refusal;
		const refused = last
			? `${refusalWords(last.refusal, last.side)}${last.target ? ` at ${last.target}` : ""}`
			: null;
		return (
			<Selected
				title={
					<Link
						to={agentPaths.agent(agent.id)}
						className={linkVariants({ variant: "quiet" })}
					>
						<AgentChip name={agent.name} />
					</Link>
				}
				aside="Selected"
			>
				<div className="flex flex-col gap-3">
					{agent.status === "blocked" ? (
						<p className="border border-destructive bg-destructive/10 px-3.5 py-2.5">
							<b>Can't do its job.</b>{" "}
							{since && llmName
								? `Since ${since} it sends to ${llmName}.`
								: `${agent.refused_runs} runs refused in the last 24 hours.`}
							{refused && ` Last refused: ${refused}.`}
						</p>
					) : agent.status === "sees_nothing" ? (
						<p className="font-medium text-warning">
							Sees nothing: it has no job.
						</p>
					) : null}
					<PropertyList labelWidth={110}>
						<PropertyRow label="Job">
							{job ? (
								<PolicyName name={job.name} onOpen={openPolicy(job.id)} />
							) : (
								"None"
							)}
						</PropertyRow>
						<PropertyRow label="Reaches">
							{job ? <Reaches policy={job} /> : "Nothing"}
						</PropertyRow>
						<PropertyRow label="Sends to">
							{agent.sends_to.length === 0 && "Nowhere yet"}
							<div className="flex flex-col gap-1">
								{agent.sends_to.map(({ destination_id: d }) => {
									const dest = destination(d);
									return dest ? (
										<DestinationChip
											key={d}
											name={dest.name}
											kind={dest.kind}
											isPrivate={dest.private}
										/>
									) : null;
								})}
							</div>
						</PropertyRow>
						<PropertyRow label="Capped by">
							{agent.sends_to.length === 0 && "—"}
							<div className="flex flex-col gap-1">
								{agent.sends_to.map(({ destination_id: d }) => {
									const cap = policy(destination(d)?.cap_id);
									return (
										<span key={d}>
											{cap ? cap.name : `${destination(d)?.name ?? d}: none`}
										</span>
									);
								})}
							</div>
						</PropertyRow>
						{since && (
							<PropertyRow label={`Since ${since}`}>
								{agent.refused_runs_since === 0
									? "No run refused"
									: `${agent.refused_runs_since} ${agent.refused_runs_since === 1 ? "run" : "runs"} refused${refused ? `, the last: ${refused}` : ""}`}
							</PropertyRow>
						)}
					</PropertyList>
					<div className="flex gap-2">
						<Button asChild size="sm">
							<Link
								to={accessPaths.check(
									agent.id,
									agent.sends_to[0]?.destination_id,
								)}
							>
								Check access
							</Link>
						</Button>
						{job && (
							<Button asChild size="sm" variant="outline">
								<Link to={accessPaths.policy(job.id)}>Open policy</Link>
							</Button>
						)}
					</div>
				</div>
			</Selected>
		);
	}

	if (ref.kind === "job" || ref.kind === "cap") {
		const p = policy(ref.id);
		if (!p) return null;
		const agents = overview.agents.filter((a) => a.job_id === p.id);
		const capped = overview.destinations.filter((d) => d.cap_id === p.id);
		return (
			<Selected title={<PolicyName name={p.name} />} aside="Selected">
				<div className="flex flex-col gap-3">
					<PropertyList labelWidth={110}>
						<PropertyRow label="Used as">
							{p.used_as.length ? p.used_as.join(" · ") : "Not attached"}
						</PropertyRow>
						<PropertyRow label="Reaches">
							<Reaches policy={p} />
						</PropertyRow>
						{agents.length > 0 && (
							<PropertyRow label="Job of">
								<div className="flex flex-col gap-1">
									{agents.map((a) => (
										<AgentChip key={a.id} name={a.name} />
									))}
								</div>
							</PropertyRow>
						)}
						{capped.length > 0 && (
							<PropertyRow label="Caps">
								<div className="flex flex-col gap-1">
									{capped.map((d) => (
										<DestinationChip
											key={d.id}
											name={d.name}
											kind={d.kind}
											isPrivate={d.private}
										/>
									))}
								</div>
							</PropertyRow>
						)}
					</PropertyList>
					<Button asChild size="sm" className="self-start">
						<Link to={accessPaths.policy(p.id)}>Open policy</Link>
					</Button>
				</div>
			</Selected>
		);
	}

	if (ref.kind === "destination") {
		const d = destination(ref.id);
		if (!d) return null;
		const cap = policy(d.cap_id);
		const senders = overview.agents.filter((a) =>
			a.sends_to.some((s) => s.destination_id === d.id),
		);
		return (
			<Selected
				title={
					<DestinationChip name={d.name} kind={d.kind} isPrivate={d.private} />
				}
				aside="Selected"
			>
				<div className="flex flex-col gap-3">
					<PropertyList labelWidth={110}>
						<PropertyRow label="Kind">{KIND[d.kind] ?? d.kind}</PropertyRow>
						<PropertyRow label="Capped by">
							{cap ? (
								<PolicyName name={cap.name} onOpen={openPolicy(cap.id)} />
							) : (
								"Sees nothing"
							)}
						</PropertyRow>
						<PropertyRow label="Sent to by">
							{senders.length ? (
								<div className="flex flex-col gap-1">
									{senders.map((a) => (
										<AgentChip key={a.id} name={a.name} />
									))}
								</div>
							) : (
								"No agent"
							)}
						</PropertyRow>
					</PropertyList>
					<div className="flex gap-2">
						<Button asChild size="sm" variant="outline">
							<Link to={accessPaths.check(senders[0]?.id, d.id)}>
								Check access
							</Link>
						</Button>
						{cap && (
							<Button asChild size="sm">
								<Link to={accessPaths.policy(cap.id)}>Open policy</Link>
							</Button>
						)}
					</div>
				</div>
			</Selected>
		);
	}

	// A model, path or tool: the jobs that reach it.
	const reachedBy = overview.policies.filter((p) =>
		[
			...p.models.map((m) => nodeId("model", `${m.graph}/${m.model}`)),
			...p.paths.map((f) => nodeId("path", `${f.connection_id}/${f.path}`)),
			...p.tools.map((t) => nodeId("tool", `${t.connection_id}/${t.tool}`)),
		].includes(id),
	);
	const title = ref.id.slice(ref.id.indexOf("/") + 1);
	const modelOf = (p: Overview["policies"][number]) =>
		ref.kind === "model"
			? p.models.find((m) => `${m.graph}/${m.model}` === ref.id)
			: undefined;
	return (
		<Selected
			title={<span className="font-mono">{title}</span>}
			aside="Selected"
		>
			<PropertyList>
				<PropertyRow label="Reached by">
					<div className="flex flex-col gap-1">
						{reachedBy.map((p) => (
							<PolicyName key={p.id} name={p.name} onOpen={openPolicy(p.id)} />
						))}
					</div>
				</PropertyRow>
				{reachedBy.map((p) => {
					const m = modelOf(p);
					return m ? (
						<PropertyRow key={p.id} label={`${p.name} gives`}>
							{m.fields.length ? (
								<ul className="flex flex-col gap-1">
									{m.fields.map((f) => (
										<li key={f.field} className="flex items-center gap-2">
											<span className="truncate font-mono">{f.field}</span>
											<AccessLevelBadge level={f.level} />
										</li>
									))}
									{m.field_count > m.fields.length && (
										<li className="text-muted-foreground">
											and {m.field_count - m.fields.length} more
										</li>
									)}
								</ul>
							) : (
								"No field"
							)}
						</PropertyRow>
					) : null;
				})}
			</PropertyList>
		</Selected>
	);
}
