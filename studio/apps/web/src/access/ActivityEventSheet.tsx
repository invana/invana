/**
 * One event of Access › Activity › Events, docked at the right of the events (the table stays readable beside it): exactly what was sent, each field it carried
 * with its level and how it went, the job and the cap it was sent under, why it was refused, and its run:
 * the question and when it was asked, with **Open the run**. What was sent needs a fresh sign-in, so the sheet asks for one as it opens.
 * An agent's write to a file store has **Undo**, which puts back what the path held, while the engine keeps it.
 *
 *     <ActivityEventSheet id={step} onClose={() => …} />
 */

import {
	AccessLevelBadge,
	Button,
	Eyebrow,
	PanelBox,
	PropertyList,
	PropertyRow,
	RefusalCard,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemOf } from "@invana-studio/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { kindLabel } from "@/agents/parts";
import { agentPaths } from "@/agents/paths";
import { readStepEvent, type StepEvent } from "@/agents/queries";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { ProblemAlert } from "@/app/ProblemAlert";
import { PolicyName } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { tokens, took } from "@/conversations/format";
import { useSettingsRoute } from "@/settings/route";
import { refusalWords } from "./ActivityHeader";
import { undoWrite } from "./activityQueries";
import { accessPaths } from "./paths";
import { usePolicies } from "./queries";

/** Where an agent's write stands, in words, for each `undo` state but `can`. */
const UNDO_WORDS = {
	done: "Undone: the path holds what it held before.",
	expired: "Kept 30 days; this write can no longer be undone.",
} as const;

/** How a field went, by the level it was sent at. */
function sentAs(f: StepEvent["fields"][number]): string {
	switch (f.level) {
		case "readable":
			return "real values";
		case "masked":
			return `${f.stand_ins.toLocaleString()} stand-ins`;
		case "metadata_only":
			return "name only";
		default:
			return "not sent";
	}
}

interface Refusal {
	detail?: string;
	side?: string;
	policy?: string;
	target?: string;
}

export function ActivityEventSheet({
	id,
	onClose,
}: {
	id: string;
	onClose: () => void;
}) {
	const fresh = useFreshSignIn();
	const { run } = fresh;
	const policies = usePolicies();
	const settings = useSettingsRoute();
	/** A policy the event names, as a link to its page: names are unique among the person's policies. */
	const policyLink = (name: string | null | undefined) => {
		if (!name) return "—";
		const found = policies.data?.find((p) => p.name === name);
		return (
			<PolicyName
				name={name}
				to={found ? accessPaths.policy(found.id) : undefined}
			/>
		);
	};
	const [event, setEvent] = useState<StepEvent | null>(null);
	const [error, setError] = useState<unknown>(null);
	const [asked, setAsked] = useState(false);
	const [undoing, setUndoing] = useState(false);
	const queries = useQueryClient();

	const reveal = useCallback(async () => {
		setError(null);
		setAsked(false);
		try {
			const read = await run(() => readStepEvent(id));
			if (read) setEvent(read);
			else setAsked(true);
		} catch (e) {
			setError(e);
		}
	}, [id, run]);

	useEffect(() => {
		void reveal();
	}, [reveal]);

	const undo = async () => {
		setError(null);
		setUndoing(true);
		try {
			if (await run(() => undoWrite(id))) {
				void queries.invalidateQueries({ queryKey: ["activity"] });
				await reveal();
			}
		} catch (e) {
			setError(e);
		} finally {
			setUndoing(false);
		}
	};

	const refusal = event?.refusal_detail as Refusal | null | undefined;
	const file =
		event?.kind === "file_read" ||
		event?.kind === "file_write" ||
		event?.kind === "file_undo";

	return (
		<aside
			aria-label="Event"
			className="flex w-[460px] shrink-0 flex-col border-l bg-popover shadow-[-16px_0_40px_hsl(220_10%_2%/0.12)]"
		>
			<div className="flex items-start gap-2 border-b px-4 py-3.5">
				<div className="flex min-w-0 flex-1 flex-col gap-1">
					<b>
						{event
							? `${event.state === "refused" ? "Refused" : kindLabel(event.kind)} · ${new Date(event.created_at).toLocaleTimeString([], { hourCycle: "h23" })}`
							: "Event"}
					</b>
					{event && (
						<span className="text-muted-foreground text-sm">
							{[
								event.agent ?? "no agent",
								event.destination,
								event.name,
								tokens(event.tokens_in, event.tokens_out),
							]
								.filter(Boolean)
								.join(" · ")}
						</span>
					)}
				</div>
				<button
					type="button"
					aria-label="Close"
					className="text-muted-foreground text-sm hover:text-foreground"
					onClick={onClose}
				>
					✕
				</button>
			</div>
			<div className="flex flex-col gap-3.5 overflow-auto px-4 py-3.5">
				{error != null ? (
					problemOf(error)?.code === "files.changed_since" ? (
						<ProblemAlert
							error={error}
							fixes={{ "open-file": () => settings.go("connections") }}
						/>
					) : (
						<ErrorAlert error={error} onRetry={reveal} />
					)
				) : asked ? (
					<div className="flex flex-col items-start gap-2">
						<p className="text-muted-foreground text-sm">
							What was sent needs a sign-in from the last five minutes.
						</p>
						<Button size="sm" variant="outline" onClick={reveal}>
							Show what was sent
						</Button>
					</div>
				) : !event ? (
					<Loading />
				) : (
					<>
						{event.state === "refused" && (
							<RefusalCard label={refusalWords(event.refusal, refusal?.side)}>
								<p>{refusal?.detail ?? event.refusal}</p>
								{refusal?.policy && (
									<p className="text-muted-foreground text-sm">
										Policy {refusal.policy}
										{refusal.side && ` · held by ${refusal.side}`}
										{refusal.target && ` · ${refusal.target}`}
									</p>
								)}
							</RefusalCard>
						)}
						<section className="flex flex-col gap-1.5">
							<Eyebrow>Exactly what was sent</Eyebrow>
							{event.sent?.trim() ? (
								<pre className="max-h-80 overflow-auto whitespace-pre-wrap border bg-card px-3 py-2 font-mono text-sm">
									{event.sent}
								</pre>
							) : (
								<p className="text-muted-foreground text-sm">
									{event.state === "refused" ||
									(event.state === "failed" && event.sent === "" && !file)
										? "Nothing was sent."
										: event.waiting
											? "Nothing was sent yet: it waits for approval."
											: file
												? "A file step keeps its path; the text is in the run's LLM steps."
												: "Its text was cleared with its conversation."}
								</p>
							)}
						</section>
						{event.undo && (
							<PanelBox title="Undo">
								{event.undo === "can" ? (
									<div className="flex flex-col items-start gap-2">
										<p className="text-muted-foreground text-sm">
											Put back what {event.name} held before {event.agent} wrote
											it.
										</p>
										<Button
											size="sm"
											variant="outline"
											disabled={undoing}
											onClick={undo}
										>
											Undo this write
										</Button>
									</div>
								) : (
									<p className="text-muted-foreground text-sm">
										{UNDO_WORDS[event.undo]}
									</p>
								)}
							</PanelBox>
						)}
						{event.fields.length > 0 && (
							<Table>
								<TableHeader>
									<TableRow>
										<TableHead>Carried</TableHead>
										<TableHead>Level</TableHead>
										<TableHead>As</TableHead>
									</TableRow>
								</TableHeader>
								<TableBody>
									{event.fields.map((f) => (
										<TableRow key={f.target}>
											<TableCell className="font-mono">{f.target}</TableCell>
											<TableCell>
												<AccessLevelBadge level={f.level} />
											</TableCell>
											<TableCell className="whitespace-nowrap text-muted-foreground">
												{sentAs(f)}
											</TableCell>
										</TableRow>
									))}
								</TableBody>
							</Table>
						)}
						<PropertyList>
							<PropertyRow label="Job">{policyLink(event.job)}</PropertyRow>
							<PropertyRow label="Cap">{policyLink(event.cap)}</PropertyRow>
							<PropertyRow label="Took">{took(event.took_ms)}</PropertyRow>
							{event.question != null && (
								<PropertyRow label="Run">
									{event.asked_at &&
										`${new Date(event.asked_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", hourCycle: "h23" })} · `}
									“{event.question}”
								</PropertyRow>
							)}
						</PropertyList>
						{event.run_id && (
							<Button asChild size="sm" className="self-start">
								<Link to={agentPaths.run(event.run_id)}>Open the run</Link>
							</Button>
						)}
					</>
				)}
				{fresh.dialog}
			</div>
		</aside>
	);
}
