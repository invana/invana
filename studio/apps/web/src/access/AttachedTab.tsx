/**
 * A policy › Attached to: the agents it is the job of and where each sends, the LLM providers and MCP
 * servers it caps, what the caps where its agents send hold back, and **Attach** (a modal).
 *
 * | Section | From |
 * |---|---|
 * | As a job | `PolicyOut.attached` (`kind: job`), each agent's destinations from the limits |
 * | As a cap | `PolicyOut.attached` (`kind: cap`), Private or Cloud from the overview |
 * | What limits it | `GET /api/policies/{id}/limits` |
 * | Attach | agents and destinations, those that see nothing first, each agent with what its job needs that this
 * policy leaves out (the engine's `/fits`, by names only); attaching replaces the one it had |
 *
 * Attaching a job, or a cap on a Cloud destination, needs a fresh sign-in; detaching needs none.
 */

import {
	Badge,
	Button,
	PanelBox,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Plus } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { useAgents } from "@/agents/queries";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { ErrorAlert, Loading } from "@/app/states";
import {
	AgentChip,
	ChoiceDialog,
	ChoiceList,
	DestinationChip,
	KIND,
} from "./parts";
import { accessPaths } from "./paths";
import {
	type Limit,
	type Policy,
	type Target,
	useAgentFits,
	useAttach,
	useDetach,
	useLimits,
	useOverview,
} from "./queries";

/** What a cap holds back from an agent: "file content · Billing" when it holds back whole files or models, else
 * the fields and paths it lowers. */
function heldBack(l: Limit): string {
	const h = l.held;
	if (h.gets_all) return "nothing";
	const whole = [...(h.files ? ["file content"] : []), ...h.models];
	if (whole.length) return whole.join(" · ");
	const fields = h.more_fields
		? [...h.fields, `${h.more_fields} more fields`]
		: h.fields;
	return [...fields, ...h.paths].join(" · ") || "—";
}

export function AttachedTab({ policy }: { policy: Policy }) {
	const limits = useLimits(policy.id);
	const overview = useOverview();
	const [attaching, setAttaching] = useState(false);
	const jobs = policy.attached.filter((a) => a.kind === "job");
	const caps = policy.attached.filter((a) => a.kind === "cap");
	const kindOf = (id: string | null | undefined) =>
		overview.data?.destinations.find((d) => d.id === id)?.kind;

	return (
		<div className="flex flex-col gap-4">
			<PanelBox
				title="As a job"
				aside={
					<span className="text-muted-foreground text-sm">
						agents that work under this policy
					</span>
				}
				flush
			>
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Agent</TableHead>
							<TableHead>Sends to</TableHead>
							<TableHead className="w-32" />
						</TableRow>
					</TableHeader>
					<TableBody>
						{jobs.map((a) => {
							const sends =
								limits.data?.filter((l) => l.agent_id === a.agent_id) ?? [];
							return (
								<TableRow key={a.agent_id}>
									<TableCell>
										<AgentChip name={a.name} />
									</TableCell>
									<TableCell>
										<span className="flex flex-wrap gap-1">
											{sends.map((l) => (
												<DestinationChip
													key={l.destination_id}
													name={l.destination}
													kind={kindOf(l.destination_id)}
													isPrivate={l.private}
												/>
											))}
										</span>
									</TableCell>
									<TableCell className="text-right">
										<Button asChild size="sm" variant="outline">
											<Link
												to={accessPaths.check(
													a.agent_id ?? undefined,
													sends[0]?.destination_id,
												)}
											>
												Check access
											</Link>
										</Button>
									</TableCell>
								</TableRow>
							);
						})}
						{jobs.length === 0 && (
							<TableRow>
								<TableCell colSpan={3} className="text-muted-foreground">
									No agent works under {policy.name}.
								</TableCell>
							</TableRow>
						)}
					</TableBody>
				</Table>
			</PanelBox>

			<PanelBox
				title="As a cap"
				aside={
					<span className="text-muted-foreground text-sm">
						LLM providers and MCP servers it holds
					</span>
				}
			>
				{caps.length === 0 ? (
					<p className="text-muted-foreground text-sm">
						{policy.name} caps nothing.
					</p>
				) : (
					<span className="flex flex-wrap gap-2">
						{caps.map((a) => (
							<DestinationChip
								key={a.connection_id}
								name={a.name}
								kind={kindOf(a.connection_id)}
								isPrivate={a.private}
							/>
						))}
					</span>
				)}
			</PanelBox>

			<PanelBox
				title="What limits it"
				aside={
					<span className="text-muted-foreground text-sm">
						the caps of where its agents send
					</span>
				}
				flush
			>
				{limits.isPending ? (
					<Loading />
				) : limits.isError ? (
					<ErrorAlert error={limits.error} />
				) : (
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Agent</TableHead>
								<TableHead>Destination</TableHead>
								<TableHead>Its cap</TableHead>
								<TableHead>Holds back</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{limits.data.map((l) => (
								<TableRow key={`${l.agent_id}-${l.destination_id}`}>
									<TableCell>{l.agent}</TableCell>
									<TableCell>
										<DestinationChip
											name={l.destination}
											kind={kindOf(l.destination_id)}
											isPrivate={l.private}
										/>
									</TableCell>
									<TableCell>
										{l.cap ?? (
											<Badge variant="soft" size="sm" tone="warning">
												sees nothing
											</Badge>
										)}
									</TableCell>
									<TableCell className="font-mono text-sm">
										{heldBack(l)}
									</TableCell>
								</TableRow>
							))}
							{limits.data.length === 0 && (
								<TableRow>
									<TableCell colSpan={4} className="text-muted-foreground">
										No agent of this policy sends anywhere yet.
									</TableCell>
								</TableRow>
							)}
						</TableBody>
					</Table>
				)}
			</PanelBox>

			<div className="flex flex-wrap items-center gap-3">
				<Button size="sm" onClick={() => setAttaching(true)}>
					<Plus />
					Attach
				</Button>
				<span className="text-muted-foreground text-sm">
					Changing this policy changes it for every agent above. Need it for one
					agent only? Duplicate it and attach the copy.
				</span>
			</div>
			{attaching && (
				<AttachDialog policy={policy} onClose={() => setAttaching(false)} />
			)}
		</div>
	);
}

/** Agents (as a job) and destinations (as a cap), each a checkbox; a toggle attaches or detaches at once. */
function AttachDialog({
	policy,
	onClose,
}: {
	policy: Policy;
	onClose: () => void;
}) {
	const agents = useAgents();
	const overview = useOverview();
	const fits = useAgentFits(policy.id);
	const attach = useAttach();
	const detach = useDetach();
	const fresh = useFreshSignIn();
	const error = [attach.error, detach.error].find(
		(e) => e && (e as { code?: string }).code !== "auth.reauth_required",
	);
	const toggle = (to: Target, on: boolean) => {
		// The mutations hold and show their own errors.
		if (on)
			fresh
				.run(() => attach.mutateAsync({ policy: policy.id, to }))
				.catch(() => undefined);
		else
			detach
				.mutateAsync({ policy: policy.id, from: to })
				.catch(() => undefined);
	};
	const blindFirst = <T,>(xs: T[], blind: (x: T) => boolean) => [
		...xs.filter(blind),
		...xs.filter((x) => !blind(x)),
	];
	const jobOf = (id: string) =>
		policy.attached.some((a) => a.kind === "job" && a.agent_id === id);
	const capOf = (id: string) =>
		policy.attached.some((a) => a.kind === "cap" && a.connection_id === id);
	const busy = attach.isPending || detach.isPending;
	/** What the agent's job needs that this policy leaves out: "its job needs post_message". */
	const needs = (id: string) => {
		const fit = fits.data?.find((f) => f.agent_id === id);
		const wanted = [
			...(fit?.refused ?? []).map((r) => r.slice(r.indexOf("/") + 1)),
			...(fit?.short ?? []).map((f) => f.slice(f.lastIndexOf(".") + 1)),
		];
		return wanted.length ? ` · its job needs ${wanted.join(", ")}` : "";
	};

	return (
		<ChoiceDialog
			title={`Attach ${policy.name} to…`}
			note="An agent has one job, a destination one cap: attaching replaces the one it has."
			onClose={onClose}
		>
			{agents.isPending || overview.isPending ? (
				<Loading />
			) : agents.isError || overview.isError ? (
				<ErrorAlert error={agents.error ?? overview.error} />
			) : (
				<div className="flex flex-col gap-4">
					<section className="flex flex-col gap-2">
						<h3 className="font-semibold">As a job: agents</h3>
						<ChoiceList
							empty="You have no agents."
							choices={blindFirst(agents.data, (a) => !a.job).map((a) => ({
								id: a.id,
								label: a.name,
								hint: `${
									a.job
										? jobOf(a.id)
											? "agent · its job"
											: `agent · its job is ${a.job.name}`
										: "agent · sees nothing"
								}${needs(a.id)}`,
								checked: jobOf(a.id),
							}))}
							onToggle={
								busy ? undefined : (id, on) => toggle({ agent_id: id }, on)
							}
						/>
					</section>
					<section className="flex flex-col gap-2">
						<h3 className="font-semibold">
							As a cap: LLM providers and MCP servers
						</h3>
						<ChoiceList
							empty="You have no LLM provider or MCP server."
							choices={blindFirst(
								overview.data.destinations,
								(d) => !d.cap_id,
							).map((d) => ({
								id: d.id,
								label: d.name,
								hint: [
									KIND[d.kind],
									d.private ? "Private" : "Cloud",
									d.cap_id ? null : "sees nothing",
								]
									.filter(Boolean)
									.join(" · "),
								checked: capOf(d.id),
							}))}
							onToggle={
								busy ? undefined : (id, on) => toggle({ connection_id: id }, on)
							}
						/>
					</section>
					{error && (
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(error)}
						</p>
					)}
				</div>
			)}
			{fresh.dialog}
		</ChoiceDialog>
	);
}
