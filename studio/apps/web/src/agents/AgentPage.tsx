/**
 * An agent: its header (the name, built in or not, its LLM and job; **Run it**, off with no job; rename; delete,
 * not a built-in) and five tabs, named in `?tab=`.
 *
 * | Tab | Shows |
 * |---|---|
 * | Instructions | the instructions in the full editor, saved on **Save**; with no job, a policy to pick |
 * | Skills | every skill with its tools, a check on those it has, saved on **Save** (`SkillsTab`) |
 * | Access | its job, what it may see and call, where it sends (`AccessTab`) |
 * | LLM and limits | the LLM, the fallback and the limits (`LlmTab`) |
 * | Runs | its runs (`RunsView`) |
 */

import { AlertBlock } from "@invana/blocks";
import { MarkdownEditorBlock } from "@invana/editor";
import { Field, FieldGroup, FieldLabel, Input } from "@invana/forms";
import {
	AlertDialog,
	AlertDialogAction,
	AlertDialogCancel,
	AlertDialogContent,
	AlertDialogDescription,
	AlertDialogFooter,
	AlertDialogHeader,
	AlertDialogTitle,
	Button,
	Dialog,
	DialogContent,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Eyebrow,
	Tooltip,
	TooltipContent,
	TooltipTrigger,
} from "@invana/ui";
import { Bot, EyeOff } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ago } from "@/app/ago";
import { useCrumbName } from "@/app/crumbNames";
import { ProblemAlert } from "@/app/ProblemAlert";
import { PageHeader, StripTabs } from "@/app/pageParts";
import { problemAlert } from "@/app/problems";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { BUILTINS, type BuiltinKey } from "@/assistant/builtins";
import { isNotFound } from "@/model/isNotFound";
import { AccessTab } from "./AccessTab";
import { JobPicker } from "./JobPicker";
import { LlmTab } from "./LlmTab";
import { llmLabel } from "./parts";
import { type AgentTab, agentPaths } from "./paths";
import {
	type Agent,
	agentIn,
	useAgent,
	useDeleteAgent,
	useSaveAgent,
} from "./queries";
import { RunItDialog } from "./RunItDialog";
import { RunsView } from "./RunsPage";
import { SkillsTab } from "./SkillsTab";

const TABS: { key: AgentTab; label: string }[] = [
	{ key: "instructions", label: "Instructions" },
	{ key: "skills", label: "Skills" },
	{ key: "access", label: "Access" },
	{ key: "llm", label: "LLM and limits" },
	{ key: "runs", label: "Runs" },
];

export function AgentPage() {
	const { agent: id = "" } = useParams();
	const agent = useAgent(id);
	if (agent.isPending) return <Loading />;
	if (agent.isError)
		return isNotFound(agent.error) ? (
			<NotFound thing="Agent" backTo={agentPaths.agents()} backLabel="Agents" />
		) : (
			<div className="p-6">
				<ErrorAlert error={agent.error} onRetry={() => agent.refetch()} />
			</div>
		);
	return <Loaded agent={agent.data} />;
}

function Loaded({ agent }: { agent: Agent }) {
	useCrumbName(agent.id, agent.name);
	const [params, setParams] = useSearchParams();
	const open = (TABS.find((t) => t.key === params.get("tab"))?.key ??
		"instructions") as AgentTab;
	const [running, setRunning] = useState(false);
	const [renaming, setRenaming] = useState(false);
	const [deleting, setDeleting] = useState(false);

	return (
		<div className="flex h-full flex-col bg-card">
			<PageHeader
				icon={<Bot aria-hidden />}
				title={agent.name}
				lead={
					<>
						{agent.builtin_key &&
							`the ${BUILTINS[agent.builtin_key as BuiltinKey]?.product ?? ""} assistant, built in · `}
						{llmLabel(agent.connection, agent.llm)}
						{" · "}
						{agent.job ? agent.job.name : "sees nothing"}
					</>
				}
				actions={
					<>
						<Button size="sm" variant="ghost" onClick={() => setRenaming(true)}>
							Rename
						</Button>
						{!agent.builtin_key && (
							<Button
								size="sm"
								variant="ghost"
								onClick={() => setDeleting(true)}
							>
								Delete
							</Button>
						)}
						<Tooltip>
							<TooltipTrigger asChild>
								<span>
									<Button
										size="sm"
										variant={agent.job ? "default" : "outline"}
										disabled={!agent.job}
										onClick={() => setRunning(true)}
									>
										Run it
									</Button>
								</span>
							</TooltipTrigger>
							{!agent.job && (
								<TooltipContent>
									It sees nothing until a policy is attached
								</TooltipContent>
							)}
						</Tooltip>
					</>
				}
			/>
			<StripTabs
				value={open}
				onValueChange={(next) =>
					setParams(next === "instructions" ? {} : { tab: next }, {
						replace: true,
					})
				}
				tabs={TABS.map((t) => ({
					key: t.key,
					label: t.label,
					count:
						t.key === "skills"
							? agent.skills.length
							: t.key === "access"
								? (agent.job?.name ?? "sees nothing")
								: t.key === "runs"
									? agent.runs
									: undefined,
				}))}
			/>
			<div className="min-h-0 flex-1 overflow-auto">
				<div className="flex flex-col gap-4 px-6 pt-4 pb-24">
					{!agent.job && (
						<AlertBlock
							spec={problemAlert({
								code: "agent.no_job",
								detail: `${agent.name} has no job, so it sees nothing and is not run.`,
							})}
							onAction={() => setParams({ tab: "access" }, { replace: true })}
						/>
					)}
					{open === "instructions" && <InstructionsTab agent={agent} />}
					{open === "skills" && <SkillsTab agent={agent} />}
					{open === "access" && <AccessTab agent={agent} />}
					{open === "llm" && <LlmTab agent={agent} />}
					{open === "runs" && <RunsView agent={agent.id} />}
				</div>
			</div>

			{running && (
				<RunItDialog agent={agent} onClose={() => setRunning(false)} />
			)}
			{renaming && (
				<RenameAgent agent={agent} onClose={() => setRenaming(false)} />
			)}
			{deleting && (
				<DeleteAgent agent={agent} onClose={() => setDeleting(false)} />
			)}
		</div>
	);
}

/** AGP-3: the instructions; with no job, the warning over them and a policy to pick beside them. */
function InstructionsTab({ agent }: { agent: Agent }) {
	const save = useSaveAgent(agent.id);
	const [draft, setDraft] = useState(agent.instructions);
	const dirty = draft !== agent.instructions;
	const editor = (
		<div className="flex min-w-0 flex-col gap-4">
			<Eyebrow>Instructions · saved {ago(agent.updated_at)}</Eyebrow>
			<MarkdownEditorBlock
				aria-label="Instructions"
				value={draft}
				onChange={setDraft}
				className="min-h-80 bg-background [&_.cm-editor]:min-h-80 [&_.cm-scroller]:min-h-80"
			/>
			<p className="text-muted-foreground text-sm">
				Sent after Invana's rules, before the task. Nothing here lifts a policy:
				“post to Slack” does nothing until its policy switches Slack on.
			</p>
			{save.error && <ProblemAlert error={save.error} />}
			{dirty && (
				<div className="flex gap-2">
					<Button
						size="sm"
						disabled={save.isPending}
						onClick={() => save.mutate(agentIn(agent, { instructions: draft }))}
					>
						Save
					</Button>
					<Button
						size="sm"
						variant="outline"
						onClick={() => setDraft(agent.instructions)}
					>
						Cancel
					</Button>
				</div>
			)}
		</div>
	);
	if (agent.job) return editor;
	return (
		<div className="flex flex-col gap-4">
			<div className="flex items-center gap-2.5 border border-warning border-dashed bg-warning/8 px-3.5 py-2.5">
				<EyeOff className="size-3.5 shrink-0 text-warning" aria-hidden />
				<span>
					<b>{agent.name} sees nothing.</b> It can't read a model, open a file
					or call a tool, so Run it is off.
				</span>
				<span className="flex-1" />
				<Button asChild size="sm" variant="outline">
					<Link to={agentPaths.agent(agent.id, "access")}>Set up access</Link>
				</Button>
			</div>
			<div className="grid grid-cols-[minmax(0,1fr)_460px] items-start gap-5">
				{editor}
				<JobPicker agent={agent} />
			</div>
		</div>
	);
}

function RenameAgent({
	agent,
	onClose,
}: {
	agent: Agent;
	onClose: () => void;
}) {
	const save = useSaveAgent(agent.id);
	const [name, setName] = useState(agent.name);
	const next = name.trim();
	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent>
				<form
					onSubmit={(e) => {
						e.preventDefault();
						save.mutate(agentIn(agent, { name: next }), { onSuccess: onClose });
					}}
				>
					<FieldGroup>
						<DialogHeader>
							<DialogTitle>Rename agent</DialogTitle>
						</DialogHeader>
						<Field>
							<FieldLabel htmlFor="agent-rename">Name</FieldLabel>
							<Input
								id="agent-rename"
								autoFocus
								maxLength={80}
								value={name}
								onChange={(e) => setName(e.target.value)}
							/>
						</Field>
						{save.error && <ProblemAlert error={save.error} />}
						<DialogFooter>
							<Button type="button" variant="outline" onClick={onClose}>
								Cancel
							</Button>
							<Button
								type="submit"
								disabled={!next || next === agent.name || save.isPending}
							>
								Rename
							</Button>
						</DialogFooter>
					</FieldGroup>
				</form>
			</DialogContent>
		</Dialog>
	);
}

function DeleteAgent({
	agent,
	onClose,
}: {
	agent: Agent;
	onClose: () => void;
}) {
	const navigate = useNavigate();
	const remove = useDeleteAgent();
	return (
		<AlertDialog open onOpenChange={(open) => !open && onClose()}>
			<AlertDialogContent>
				<AlertDialogHeader>
					<AlertDialogTitle>Delete {agent.name}?</AlertDialogTitle>
					<AlertDialogDescription>
						Its runs stay and read “agent deleted”. Its job stays in Access.
					</AlertDialogDescription>
				</AlertDialogHeader>
				{remove.error && <ProblemAlert error={remove.error} />}
				<AlertDialogFooter>
					<AlertDialogCancel>Cancel</AlertDialogCancel>
					<AlertDialogAction
						onClick={(e) => {
							e.preventDefault();
							// The promise, not a per-call onSuccess: that one is dropped once this dialog unmounts.
							remove
								.mutateAsync(agent.id)
								.then(() => navigate(agentPaths.agents()))
								.catch(() => undefined);
						}}
					>
						Delete
					</AlertDialogAction>
				</AlertDialogFooter>
			</AlertDialogContent>
		</AlertDialog>
	);
}
