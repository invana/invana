/**
 * Pick a policy for the agent's job: each of the person's policies with what it covers ("CaseFiles · 3 fields ·
 * post_message", the engine's `Fit.covers`), the engine's verdict on these
 * instructions (fits, can't read what it needs, reads more than it needs, a step it would refuse), and who
 * else it is attached to. Picking one attaches it, replacing the job it had; that needs a fresh sign-in.
 * **New policy from these instructions** opens Access's New policy, drafted from them.
 *
 *     <JobPicker agent={agent} />
 */

import {
	Badge,
	Button,
	PanelBox,
	Table,
	TableBody,
	TableCell,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Plus, Shield } from "lucide-react";
import { Link } from "react-router";
import { accessPaths } from "@/access/paths";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { ErrorAlert, Loading } from "@/app/states";
import { type Agent, type Fit, useAttachJob, useFits } from "./queries";

/** What a policy covers, in words: each model with its field count, then the paths and the tools switched on. */
function covers(fit: Fit): string {
	const { models, paths, tools } = fit.covers;
	return [
		...models.map(
			(m) =>
				`${m.model} · ${m.field_count} ${m.field_count === 1 ? "field" : "fields"}`,
		),
		paths.length
			? `${paths.length} ${paths.length === 1 ? "path" : "paths"}`
			: "",
		tools.length === 1 ? tools[0] : tools.length ? `${tools.length} tools` : "",
	]
		.filter(Boolean)
		.join(" · ");
}

/** The engine's verdict on a policy for these instructions, in words. */
function verdict(fit: Fit): { text: string; tone: "success" | "warning" } {
	const short = fit.short.length ? `can't read ${fit.short.join(", ")}` : "";
	const more = fit.more.length
		? `reads ${fit.more.join(", ")}${fit.more_count > fit.more.length ? ` (${fit.more_count} in all)` : ""}: more than it needs`
		: "";
	const parts = [short, more].filter(Boolean);
	return fit.verdict === "fits"
		? { text: "fits", tone: "success" }
		: { text: parts.join(" · "), tone: "warning" };
}

export function JobPicker({
	agent,
	title = "Pick a policy for its job",
}: {
	agent: Agent;
	title?: string;
}) {
	const fits = useFits(agent.id);
	const attach = useAttachJob(agent.id);
	const fresh = useFreshSignIn();
	const failed =
		attach.error &&
		(attach.error as { code?: string }).code !== "auth.reauth_required";

	return (
		<PanelBox
			title={title}
			aside={
				<Button asChild size="sm" variant="outline">
					<Link to={accessPaths.newPolicy(agent.id)}>
						<Plus />
						New policy from these instructions
					</Link>
				</Button>
			}
			flush
		>
			{fits.isPending ? (
				<Loading />
			) : fits.isError ? (
				<ErrorAlert error={fits.error} />
			) : fits.data.length === 0 ? (
				<p className="p-3 text-muted-foreground text-sm">
					You have no policies yet. Make one in Access, then pick it here.
				</p>
			) : (
				<Table>
					<TableBody>
						{fits.data.map((fit) => {
							const v = verdict(fit);
							const current = agent.job?.policy_id === fit.policy_id;
							return (
								<TableRow key={fit.policy_id}>
									<TableCell className="w-1/4">
										<span className="flex items-center gap-1.5 font-semibold">
											<Shield
												className="size-3 text-muted-foreground"
												aria-hidden
											/>
											{fit.policy}
										</span>
										<div className="text-muted-foreground text-sm">
											{covers(fit) || "nothing"}
										</div>
									</TableCell>
									<TableCell>
										<span
											className={
												v.tone === "success" ? "text-success" : "text-warning"
											}
										>
											{v.text}
										</span>
										{fit.refused.length > 0 && (
											<div className="text-destructive text-sm">
												refused: {fit.refused.join(", ")}
											</div>
										)}
									</TableCell>
									<TableCell className="w-28 text-right">
										{current ? (
											<Badge variant="soft" size="sm" tone="primary">
												its job
											</Badge>
										) : (
											<Button
												size="sm"
												variant="outline"
												disabled={attach.isPending}
												onClick={() =>
													// The mutation holds and shows its own error.
													fresh
														.run(() => attach.mutateAsync(fit.policy_id))
														.catch(() => undefined)
												}
											>
												Pick
											</Button>
										)}
									</TableCell>
								</TableRow>
							);
						})}
					</TableBody>
				</Table>
			)}
			{failed && (
				<p role="alert" className="p-3 text-destructive text-sm">
					{problemMessage(attach.error)}
				</p>
			)}
			{fresh.dialog}
		</PanelBox>
	);
}
