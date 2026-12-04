/**
 * Send the agent elsewhere (AC-7a), in a modal: the agent moves to another LLM, and no policy changes. Now
 * and after, side by side: where it sends, the LLM, the cap, and each field and path whose level would
 * change, from the engine's check at both places. **Send it to …** saves the agent (`PUT /api/agents/{id}`);
 * when the engine asks for a fresh sign-in, it asks for one first.
 *
 *     <CheckSendDialog agent={agent} now={check} to={choice} graph={graph} onClose={…} onSent={…} />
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
	ResourceChip,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { Server } from "lucide-react";
import { useState } from "react";
import { llmLabel } from "@/agents/parts";
import {
	type Agent,
	agentIn,
	type Check,
	type LlmChoice,
	useCheck,
	useSaveAgent,
} from "@/agents/queries";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { ErrorAlert, Loading } from "@/app/states";

function Where({ name, private: inside }: { name: string; private: boolean }) {
	return (
		<ResourceChip
			icon={<Server className="size-3" aria-hidden />}
			name={name}
			kind="LLM provider"
			tag={{
				label: inside ? "Private" : "Cloud",
				tone: inside ? "success" : "info",
			}}
		/>
	);
}

export function CheckSendDialog({
	agent,
	now,
	to,
	graph,
	onClose,
	onSent,
}: {
	agent: Agent;
	/** The check where it sends now. */
	now: Check;
	to: LlmChoice;
	graph: string;
	onClose: () => void;
	onSent: () => void;
}) {
	const after = useCheck(agent.id, to.connection_id, graph);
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

	const a = after.data;
	const fields = a
		? now.fields.flatMap((f) => {
				const next = a.fields.find((x) => x.target === f.target);
				return next && next.gets !== f.gets
					? [{ key: f.target, was: f.gets, will: next.gets }]
					: [];
			})
		: [];
	const paths = a
		? now.paths.flatMap((p) => {
				const next = a.paths.find(
					(x) => x.connection_id === p.connection_id && x.path === p.path,
				);
				return next && next.gets !== p.gets
					? [{ key: p.path, was: p.gets, will: next.gets }]
					: [];
			})
		: [];

	return (
		<Dialog open onOpenChange={(next) => !next && onClose()}>
			<DialogContent className="sm:max-w-2xl">
				<DialogHeader>
					<DialogTitle>
						Send {agent.name} to {to.connection}?
					</DialogTitle>
					<DialogDescription>
						This changes the agent, not a policy.
					</DialogDescription>
				</DialogHeader>
				{after.isPending ? (
					<Loading />
				) : after.isError ? (
					<ErrorAlert error={after.error} onRetry={() => after.refetch()} />
				) : (
					<div className="border">
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead />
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
										<Where name={now.destination} private={now.private} />
									</TableCell>
									<TableCell>
										<Where
											name={a?.destination ?? to.connection}
											private={to.private}
										/>
									</TableCell>
								</TableRow>
								<TableRow>
									<TableCell className="text-muted-foreground">LLM</TableCell>
									<TableCell className="font-mono">
										{llmLabel(agent.connection, agent.llm)}
									</TableCell>
									<TableCell className="font-mono">{to.llm}</TableCell>
								</TableRow>
								<TableRow>
									<TableCell className="text-muted-foreground">Cap</TableCell>
									<TableCell>{now.cap ?? "Sees nothing"}</TableCell>
									<TableCell>{a?.cap ?? "Sees nothing"}</TableCell>
								</TableRow>
								{[...paths, ...fields].map((r) => (
									<TableRow key={r.key}>
										<TableCell className="font-mono">{r.key}</TableCell>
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
				<ul className="list-disc pl-5 text-muted-foreground text-sm">
					<li>
						Its policy, {now.job ?? "none"}, doesn't change. No other agent is
						affected.
					</li>
					{to.private && (
						<li>Data stays inside your network, so no fresh sign-in.</li>
					)}
					<li>
						The same as changing its LLM in Agents › {agent.name} › LLM and
						limits.
					</li>
				</ul>
				{error != null && (
					<ErrorAlert error={error} title="The agent didn't move" />
				)}
				<DialogFooter>
					<Button variant="outline" onClick={onClose}>
						Cancel
					</Button>
					<Button disabled={save.isPending || !a} onClick={send}>
						Send it to {to.connection}
					</Button>
				</DialogFooter>
				{fresh.dialog}
			</DialogContent>
		</Dialog>
	);
}
