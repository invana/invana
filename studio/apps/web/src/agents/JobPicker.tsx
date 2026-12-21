/**
 * Pick a policy for the agent's job: each of the person's policies with what it covers ("CaseFiles · 3 fields ·
 * post_message", the engine's `Fit.covers`), the engine's verdict on these
 * instructions (fits, can't read what it needs, reads more than it needs, a step it would refuse), and who
 * else it is attached to. Picking one attaches it, replacing the job it had; that needs a fresh sign-in.
 * **New policy from these instructions** opens Access's New policy, drafted from them.
 *
 *     <JobPicker agent={agent} />
 */

import { Button } from "@invana/ui";
import { Eye } from "lucide-react";
import { Link } from "react-router";
import { ChoiceList } from "@/access/parts";
import { accessPaths } from "@/access/paths";
import { useProblemWords } from "@/app/Disconnected";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { ErrorAlert, Loading } from "@/app/states";
import { type Agent, type Fit, useAttachJob, useFits } from "./queries";

/** What a policy covers, in words: each model with its field count, then the paths and the tools it names. */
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
	const problemWords = useProblemWords();
	const fits = useFits(agent.id);
	const attach = useAttachJob(agent.id);
	const fresh = useFreshSignIn();
	const failed =
		attach.error &&
		(attach.error as { code?: string }).code !== "auth.reauth_required";

	const job = agent.job;
	return (
		<section className="flex flex-col gap-1.5 rounded-control border bg-popover p-2.5 shadow-lg">
			<span className="flex items-center gap-2 px-1 py-1 text-muted-foreground text-sm">
				<Eye className="size-3 shrink-0" aria-hidden />
				{title}
			</span>
			{fits.isPending ? (
				<Loading />
			) : fits.isError ? (
				<ErrorAlert error={fits.error} />
			) : (
				<ChoiceList
					empty="You have no policies yet. Make one in Access, then pick it here."
					choices={fits.data.map((fit) => ({
						id: fit.policy_id,
						label: fit.policy,
						hint: covers(fit) || "nothing",
						checked: job?.policy_id === fit.policy_id,
						aside: <Verdict fit={fit} />,
					}))}
					onToggle={(id, on) => {
						if (!on || attach.isPending || job?.policy_id === id) return;
						// The mutation holds and shows its own error.
						fresh.run(() => attach.mutateAsync(id)).catch(() => undefined);
					}}
				/>
			)}
			{failed && (
				<p role="alert" className="px-1 text-destructive text-sm">
					{problemWords(attach.error)}
				</p>
			)}
			<div className="flex flex-wrap items-center gap-2 border-t px-1 pt-2.5">
				{job && (
					<Button asChild size="sm" variant="outline">
						<Link to={accessPaths.policy(job.policy_id)}>
							Open {job.name} in Access
						</Link>
					</Button>
				)}
				<Button asChild size="sm" variant={job ? "ghost" : "default"}>
					<Link to={accessPaths.newPolicy(agent.id)}>
						New policy from these instructions
					</Link>
				</Button>
			</div>
			{fresh.dialog}
		</section>
	);
}

/** The engine's verdict on a policy, in words at the card's right: `fits`, `can't read Hearing.date`,
 * `reads Person.name: more than it needs`; the whole verdict on hover. */
function Verdict({ fit }: { fit: Fit }) {
	const v = verdict(fit);
	const words =
		fit.verdict === "fits"
			? "fits"
			: fit.short.length
				? `can't read ${fit.short.slice(0, 2).join(", ")}${fit.short.length > 2 ? " and more" : ""}`
				: `reads ${fit.more[0] ?? "more"}${fit.more_count > 1 ? " and more" : ""}: more than it needs`;
	return (
		<span
			title={v.text}
			className={`max-w-56 text-right text-sm ${v.tone === "success" ? "text-success" : "text-warning"}`}
		>
			{words}
		</span>
	);
}
