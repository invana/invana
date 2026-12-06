/**
 * An agent › Skills: every skill there is, a row per tool with its verb and what the agent's job sets for it
 * (**Allow** until the job names it **Ask** or **Deny**, read from `GET /api/policies/check` at the agent's LLM),
 * the proposal kinds the skill may write, and a check on the skills the agent holds. The LLM is offered only its
 * skills' tools; its job still decides what each tool may read. **Save** sends the checked skills, in the engine's
 * order.
 *
 *     {open === "skills" && <SkillsTab agent={agent} />}
 */

import { Checkbox } from "@invana/forms";
import {
	Badge,
	Button,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Info } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { ModeBadge, type ToolMode } from "@/access/parts";
import { Note } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { ownLlm } from "./parts";
import { agentPaths } from "./paths";
import {
	type Agent,
	agentIn,
	useCheck,
	useLlmChoices,
	useSaveAgent,
	useSkills,
} from "./queries";

export function SkillsTab({ agent }: { agent: Agent }) {
	const skills = useSkills();
	const save = useSaveAgent(agent.id);
	const llms = useLlmChoices(agent.id);
	const check = useCheck(
		agent.id,
		agent.job ? (ownLlm(agent, llms.data)?.connection_id ?? "") : "",
		"",
	);
	/** What its job sets for one of Invana's own tools: Allow until the job names it; nothing with no job. */
	const jobMode = (tool: string): ToolMode | undefined =>
		agent.job
			? (check.data?.tools.find((t) => !t.connection_id && t.tool === tool)
					?.job ?? (check.data ? "allow" : undefined))
			: undefined;
	const [held, setHeld] = useState(() => new Set(agent.skills));
	const dirty =
		held.size !== agent.skills.length || agent.skills.some((s) => !held.has(s));
	const toggle = (name: string, on: boolean) =>
		setHeld((now) => {
			const next = new Set(now);
			if (on) next.add(name);
			else next.delete(name);
			return next;
		});

	if (skills.isPending) return <Loading />;
	if (skills.isError)
		return <ErrorAlert error={skills.error} onRetry={() => skills.refetch()} />;
	return (
		<div className="flex flex-col gap-4">
			<div className="border">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Skill</TableHead>
							<TableHead>Tool</TableHead>
							<TableHead>Verb</TableHead>
							<TableHead>Its job</TableHead>
							<TableHead>Proposes</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{skills.data.flatMap((s) =>
							s.tools.map((t, i) => {
								const mode = jobMode(t.name);
								return (
									<TableRow key={`${s.name}-${t.name}`}>
										{i === 0 && (
											<TableCell rowSpan={s.tools.length} className="align-top">
												<span className="flex items-center gap-2">
													<Checkbox
														id={`skill-${s.name}`}
														checked={held.has(s.name)}
														onCheckedChange={(on) =>
															toggle(s.name, on === true)
														}
													/>
													<label
														htmlFor={`skill-${s.name}`}
														className="flex flex-col"
													>
														<span className="font-mono font-semibold">
															{s.name}
														</span>
														<span className="text-muted-foreground text-sm">
															{s.title}
														</span>
													</label>
												</span>
											</TableCell>
										)}
										<TableCell>
											<span className="font-mono text-sm">{t.name}</span>
											<div className="text-muted-foreground text-xs">
												{t.description}
											</div>
										</TableCell>
										<TableCell>
											<Badge
												variant="soft"
												size="xs"
												tone={t.verb === "write" ? "warning" : "info"}
											>
												{t.verb}
											</Badge>
										</TableCell>
										<TableCell>
											{mode ? (
												<ModeBadge mode={mode} />
											) : (
												<span className="text-muted-foreground text-sm">—</span>
											)}
										</TableCell>
										{i === 0 && (
											<TableCell
												rowSpan={s.tools.length}
												className="align-top font-mono text-muted-foreground text-sm"
											>
												{s.kinds.length ? s.kinds.join(" · ") : "—"}
											</TableCell>
										)}
									</TableRow>
								);
							}),
						)}
					</TableBody>
				</Table>
			</div>
			<Note icon={<Info />}>
				The LLM is offered only these skills' tools, so without a propose skill
				it cannot propose, even when asked.{" "}
				{agent.job
					? `Its job, ${agent.job.name}, decides what each tool may read; a tool it sets to Ask waits for you, one it sets to Deny is refused:`
					: "It has no job yet, so it calls no tool:"}{" "}
				<Link
					to={agentPaths.agent(agent.id, "access")}
					className="text-info hover:underline"
				>
					Access tab
				</Link>
				.
			</Note>
			{save.error && (
				<p role="alert" className="text-sm text-destructive">
					{problemMessage(save.error)}
				</p>
			)}
			<div className="flex items-center gap-2">
				<Button
					size="sm"
					disabled={!dirty || save.isPending}
					onClick={() =>
						save.mutate(
							agentIn(agent, {
								skills: skills.data
									.map((s) => s.name)
									.filter((name) => held.has(name)),
							}),
						)
					}
				>
					Save
				</Button>
				{dirty ? (
					<Button
						size="sm"
						variant="outline"
						onClick={() => setHeld(new Set(agent.skills))}
					>
						Cancel
					</Button>
				) : (
					<span className="text-muted-foreground text-sm">nothing changed</span>
				)}
			</div>
		</div>
	);
}
