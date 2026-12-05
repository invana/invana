/**
 * Send the agent elsewhere (AC-7a), in a modal: the agent moves to another LLM, and no policy changes. Now
 * and after, side by side: where it sends, the LLM, the cap, and each field and path whose level would
 * change, all from the engine (`GET /api/policies/move`). **Send it to …** saves the agent
 * (`PUT /api/agents/{id}`); a move to a Cloud LLM asks for a fresh sign-in first.
 *
 *     <CheckSendDialog agent={agent} job={check.job} to={choice} onClose={…} onSent={…} />
 */

import {
	AccessLevelBadge,
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useState } from "react";
import {
	type Agent,
	agentIn,
	type LlmChoice,
	useSaveAgent,
} from "@/agents/queries";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { PolicyName } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { useMove } from "./checkQueries";
import { DestinationChip } from "./parts";

/** Where it sends, wrapping in a narrow column rather than clipping its tag. */
function Where({ name, private: inside }: { name: string; private: boolean }) {
	return (
		<span className="flex flex-wrap items-center gap-1.5 [&>span]:whitespace-normal">
			<DestinationChip name={name} kind="llm" isPrivate={inside} />
		</span>
	);
}

/** A model's name without its provider: `qwen3.5:4b`, as the boards name an LLM. */
const modelOnly = (llm: string | null | undefined) =>
	llm ? (llm.split(" · ").pop() ?? llm) : "the default LLM";

export function CheckSendDialog({
	agent,
	job,
	to,
	onClose,
	onSent,
}: {
	agent: Agent;
	/** The agent's job, by name; null when it has none. */
	job: string | null;
	to: LlmChoice;
	onClose: () => void;
	onSent: () => void;
}) {
	const move = useMove(agent.id, to.connection_id, to.llm);
	const save = useSaveAgent(agent.id);
	const fresh = useFreshSignIn();
	const [error, setError] = useState<unknown>(null);

	const send = async () => {
		setError(null);
		try {
			const saved = await fresh.run(() =>
				save.mutateAsync(
					agentIn(agent, { connection_id: to.connection_id, llm: to.llm }),
				),
			);
			if (saved) onSent();
		} catch (e) {
			setError(e);
		}
	};

	const m = move.data;
	const rows = m
		? [
				...m.paths.map((p) => ({
					key: `${p.connection_id}-${p.path}`,
					name: p.path,
					was: p.now,
					will: p.after,
				})),
				...m.fields.map((f) => ({
					key: `${f.graph}-${f.target}`,
					name: f.target.split(".").slice(1).join(".") || f.target,
					was: f.now,
					will: f.after,
				})),
			]
		: [];

	return (
		<Dialog open onOpenChange={(next) => !next && onClose()}>
			<DialogContent className="sm:max-w-[680px] [&>*]:min-w-0">
				<DialogHeader>
					<DialogTitle>
						Send {agent.name} to {to.connection}?
					</DialogTitle>
					<DialogDescription>
						This changes the agent, not a policy.
					</DialogDescription>
				</DialogHeader>
				{move.isError ? (
					<ErrorAlert error={move.error} onRetry={() => move.refetch()} />
				) : !m ? (
					<Loading />
				) : (
					<div className="overflow-x-auto border">
						<Table className="table-fixed [&_td]:whitespace-normal [&_td]:break-words">
							<TableHeader>
								<TableRow>
									<TableHead className="w-[28%]" />
									<TableHead>Now</TableHead>
									<TableHead>After</TableHead>
								</TableRow>
							</TableHeader>
							<TableBody>
								<TableRow>
									<TableCell className="text-muted-foreground">
										Sends to
									</TableCell>
									<TableCell>
										{m.now ? (
											<Where name={m.now.destination} private={m.now.private} />
										) : (
											"—"
										)}
									</TableCell>
									<TableCell>
										<Where
											name={m.after.destination}
											private={m.after.private}
										/>
									</TableCell>
								</TableRow>
								<TableRow>
									<TableCell className="text-muted-foreground">LLM</TableCell>
									<TableCell className="font-mono">
										{modelOnly(agent.llm)}
									</TableCell>
									<TableCell className="font-mono">
										{modelOnly(m.after.llm)}
									</TableCell>
								</TableRow>
								<TableRow>
									<TableCell className="text-muted-foreground">Cap</TableCell>
									<TableCell>
										{m.now?.cap ? (
											<PolicyName name={m.now.cap} />
										) : (
											"Sees nothing"
										)}
									</TableCell>
									<TableCell>
										{m.after.cap ? (
											<PolicyName name={m.after.cap} />
										) : (
											"Sees nothing"
										)}
									</TableCell>
								</TableRow>
								{rows.map((r) => (
									<TableRow key={r.key}>
										<TableCell className="text-sm">{r.name}</TableCell>
										<TableCell>
											<AccessLevelBadge level={r.was} />
										</TableCell>
										<TableCell>
											<AccessLevelBadge level={r.will} />
										</TableCell>
									</TableRow>
								))}
							</TableBody>
						</Table>
					</div>
				)}
				<div className="flex flex-col gap-1.5 text-muted-foreground text-sm">
					<span>
						Its policy, {job ?? "none"}, doesn't change. No other agent is
						affected.
						{m && !m.fresh && m.after.private
							? " Data stays inside your network, so no fresh sign-in."
							: ""}
						{m?.fresh
							? " Sending it to a Cloud LLM asks you to sign in again."
							: ""}
					</span>
					<span>
						The same as changing LLM in Agents › {agent.name} › LLM and limits.
					</span>
				</div>
				{error != null && (
					<ErrorAlert error={error} title="The agent didn't move" />
				)}
				<DialogFooter>
					<Button variant="outline" onClick={onClose}>
						Cancel
					</Button>
					<Button disabled={save.isPending || !m} onClick={send}>
						Send it to {to.connection}
					</Button>
				</DialogFooter>
				{fresh.dialog}
			</DialogContent>
		</Dialog>
	);
}
