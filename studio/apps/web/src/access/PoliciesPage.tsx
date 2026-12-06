/**
 * Access › Policies: the person's policies in every Graph, the starter first, filtered by Graph and by
 * what each is used as; what sees nothing above them, each with when it was added or the runs sent to it, and
 * its way out. An attached destination says whether it is an LLM provider or an MCP server (`destination_kind`).
 *
 * | Part | Shows |
 * |---|---|
 * | header | how many policies, agents and destinations (the overview); **Check access**, **New policy** |
 * | filters | Graph (the engine's `?graph=`), Used as (`?as=job·cap`) |
 * | Sees nothing | an agent with no job (**Set up its access**), a destination with no cap (**Give it a cap**) |
 * | a row | name and note, used as, Graphs, models, files, tools on, attached to |
 *
 * **Give it a cap** opens a modal of the person's policies; picking one attaches it as the destination's cap.
 */

import {
	RadioGroup,
	RadioGroupItem,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import {
	Badge,
	Button,
	EmptyState,
	SegmentedControl,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { EyeOff } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { agentPaths } from "@/agents/paths";
import { ago } from "@/app/ago";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { count } from "@/app/PageTitle";
import { PageHeader, PolicyName } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { useGraphs } from "@/model/queries";
import {
	AgentChip,
	ChoiceDialog,
	DestinationChip,
	KIND,
	StepPanel,
} from "./parts";
import { accessPaths } from "./paths";
import {
	type Policy,
	type SeesNothing,
	type UsedAs,
	useAttach,
	useOverview,
	usePolicies,
	useSeesNothing,
} from "./queries";

export function PoliciesPage() {
	const [params, setParams] = useSearchParams();
	const graph = params.get("graph") ?? "";
	const as = (params.get("as") ?? "") as UsedAs | "";
	const policies = usePolicies(graph, as || undefined);
	const overview = useOverview();
	const graphs = useGraphs();
	const blind = useSeesNothing();
	const [capping, setCapping] = useState<SeesNothing | null>(null);
	const pick = (key: string, value: string) => {
		const next = new URLSearchParams(params);
		if (value) next.set(key, value);
		else next.delete(key);
		setParams(next, { replace: true });
	};
	return (
		<div className="flex h-full flex-col bg-card">
			<PageHeader
				icon={null}
				title="Policies"
				lead={
					overview.data
						? [
								count(overview.data.policies.length, "policy", "policies"),
								count(overview.data.agents.length, "agent"),
								count(overview.data.destinations.length, "destination"),
							].join(" · ")
						: undefined
				}
				actions={
					<>
						<Button asChild size="sm" variant="ghost">
							<Link to={accessPaths.check()}>Check access</Link>
						</Button>
						<Button asChild size="sm">
							<Link to={accessPaths.newPolicy()}>New policy</Link>
						</Button>
					</>
				}
			/>
			<div className="min-h-0 flex-1 overflow-auto">
				<div className="flex flex-col gap-4 px-6 pt-4 pb-24">
					<div className="flex flex-wrap items-center gap-2 text-sm">
						<span className="text-muted-foreground">Graph</span>
						<SegmentedControl
							size="xs"
							aria-label="Graph"
							value={graph}
							onValueChange={(v) => pick("graph", v)}
							options={[
								{
									value: "",
									label: <Counted label="All" n={overview.data?.total} />,
								},
								...(graphs.data ?? []).map((g) => ({
									value: g.name,
									label: (
										<Counted
											label={g.name}
											n={
												overview.data
													? (overview.data.graphs.find(
															(c) => c.graph === g.name,
														)?.policies ?? 0)
													: undefined
											}
										/>
									),
								})),
							]}
						/>
						<span className="text-muted-foreground">Used as</span>
						<Select
							value={as || "either"}
							onValueChange={(v) => pick("as", v === "either" ? "" : v)}
						>
							<SelectTrigger aria-label="Used as" className="w-36">
								<SelectValue />
							</SelectTrigger>
							<SelectContent>
								<SelectItem value="either">Job and cap</SelectItem>
								<SelectItem value="job">Job</SelectItem>
								<SelectItem value="cap">Cap</SelectItem>
							</SelectContent>
						</Select>
						<span className="flex-1" />
						<span className="text-muted-foreground">
							a policy shows under every Graph its Models tab names
						</span>
					</div>

					{blind.data && blind.data.length > 0 && (
						<StepPanel title="Sees nothing">
							{blind.data.map((s) => (
								<div
									key={`${s.kind}-${s.id}`}
									className="flex items-center gap-2.5"
								>
									{s.kind === "agent" ? (
										<AgentChip name={s.name} />
									) : (
										<DestinationChip
											name={s.name}
											kind={s.kind}
											isPrivate={s.private}
										/>
									)}
									<span className="inline-flex h-6 items-center gap-1 rounded-control border border-warning border-dashed px-2 text-sm text-warning">
										<EyeOff className="size-3.5" aria-hidden />
										Sees nothing
									</span>
									<span className="text-muted-foreground text-sm">
										{s.kind === "agent"
											? `added ${ago(s.added_at)}`
											: s.runs === 0
												? "no agent runs on it yet"
												: `${count(s.runs, "run")} sent to it`}
									</span>
									<span className="flex-1" />
									{s.kind === "agent" ? (
										<Button asChild size="sm" variant="ghost">
											<Link to={agentPaths.agent(s.id, "access")}>
												Set up its access
											</Link>
										</Button>
									) : (
										<Button
											size="sm"
											variant="ghost"
											onClick={() => setCapping(s)}
										>
											Give it a cap
										</Button>
									)}
								</div>
							))}
						</StepPanel>
					)}

					{policies.isPending ? (
						<Loading />
					) : policies.isError ? (
						<ErrorAlert
							error={policies.error}
							onRetry={() => policies.refetch()}
						/>
					) : policies.data.length === 0 ? (
						<EmptyState
							title="No policy here"
							description={
								graph || as
									? "No policy matches these filters."
									: "A policy says what an agent, an LLM or a tool may see. Make one to give an agent its job."
							}
						/>
					) : (
						<div className="border">
							<Table>
								<TableHeader>
									<TableRow>
										<TableHead>Policy</TableHead>
										<TableHead>Used as</TableHead>
										<TableHead>Graphs</TableHead>
										<TableHead>Models</TableHead>
										<TableHead>Files</TableHead>
										<TableHead>Tools</TableHead>
										<TableHead>Attached to</TableHead>
									</TableRow>
								</TableHeader>
								<TableBody>
									{policies.data.map((p) => (
										<PolicyRow key={p.id} policy={p} />
									))}
								</TableBody>
							</Table>
						</div>
					)}
					<p className="text-muted-foreground text-sm">
						A job is attached to an agent. A cap is attached to an LLM provider
						or MCP server and holds what may be sent there. An agent gets the
						stricter of its job and the cap of where it sends. A policy that is
						attached can't be deleted.
					</p>
				</div>
			</div>
			{capping && (
				<CapDialog destination={capping} onClose={() => setCapping(null)} />
			)}
		</div>
	);
}

/** A filter's label with its muted count: `case-files 6`. */
function Counted({ label, n }: { label: string; n?: number }) {
	return (
		<span className="inline-flex items-center gap-1">
			{label}
			{n !== undefined && <span className="text-muted-foreground">{n}</span>}
		</span>
	);
}

function PolicyRow({ policy: p }: { policy: Policy }) {
	const used = [...new Set(p.attached.map((a) => a.kind))];
	const stores = new Set(p.paths.map((x) => x.connection_id)).size;
	const on = p.tools.filter((t) => t.mode !== "deny").length;
	return (
		<TableRow>
			<TableCell>
				<PolicyName name={p.name} to={accessPaths.policy(p.id)} />
				{(p.note || p.builtin) && (
					<div className="text-muted-foreground text-sm">
						{p.builtin
							? "starter: the shape of your data, no values, no files, no tools"
							: p.note}
					</div>
				)}
			</TableCell>
			<TableCell>
				<span className="flex gap-1">
					{used.map((u) => (
						<Badge key={u} variant="outline" size="sm">
							{u}
						</Badge>
					))}
				</span>
			</TableCell>
			<TableCell>{p.graphs.join(" · ") || "—"}</TableCell>
			<TableCell>
				{p.builtin
					? "every model"
					: p.models.length === 1 && p.models[0]
						? p.models[0].model
						: p.models.length
							? count(p.models.length, "model")
							: "—"}
			</TableCell>
			<TableCell>
				{p.paths.length
					? `${count(p.paths.length, "path")}${stores > 1 ? ` in ${stores} stores` : ""}`
					: "—"}
			</TableCell>
			<TableCell>{on ? count(on, "tool") : "—"}</TableCell>
			<TableCell>
				<span className="flex flex-wrap gap-1">
					{p.attached.map((a) =>
						a.agent_id ? (
							<AgentChip key={a.agent_id} name={a.name} />
						) : (
							<DestinationChip
								key={a.connection_id}
								name={a.name}
								kind={a.destination_kind ?? undefined}
								isPrivate={a.private}
							/>
						),
					)}
					{p.attached.length === 0 && "—"}
				</span>
			</TableCell>
		</TableRow>
	);
}

/** Pick one of the person's policies as the destination's cap: the most that may be sent there. */
function CapDialog({
	destination,
	onClose,
}: {
	destination: SeesNothing;
	onClose: () => void;
}) {
	const policies = usePolicies();
	const attach = useAttach();
	const fresh = useFreshSignIn();
	const [picked, setPicked] = useState("");
	const failed =
		attach.error &&
		(attach.error as { code?: string }).code !== "auth.reauth_required";
	return (
		<ChoiceDialog
			title={`Give ${destination.name} a cap`}
			note={`The most that may be sent to this ${KIND[destination.kind] ?? "destination"}. Until it has one, nothing is sent there.`}
			onClose={onClose}
			action={
				<Button
					disabled={!picked || attach.isPending}
					onClick={() =>
						fresh
							.run(() =>
								attach.mutateAsync({
									policy: picked,
									to: { connection_id: destination.id },
								}),
							)
							.then((done) => done && onClose())
							.catch(() => undefined)
					}
				>
					Attach as its cap
				</Button>
			}
		>
			{policies.isPending ? (
				<Loading />
			) : policies.isError ? (
				<ErrorAlert error={policies.error} />
			) : (
				<RadioGroup
					value={picked}
					onValueChange={setPicked}
					aria-label="Policy"
				>
					{policies.data.map((p) => (
						<span key={p.id} className="flex items-center gap-2">
							<RadioGroupItem id={`cap-${p.id}`} value={p.id} />
							<label htmlFor={`cap-${p.id}`} className="font-medium">
								{p.name}
							</label>
							{p.note && (
								<span className="text-muted-foreground text-sm">{p.note}</span>
							)}
						</span>
					))}
				</RadioGroup>
			)}
			{failed && (
				<p role="alert" className="text-destructive text-sm">
					{problemMessage(attach.error)}
				</p>
			)}
			{fresh.dialog}
		</ChoiceDialog>
	);
}
