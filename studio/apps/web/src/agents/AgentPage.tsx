/**
 * An agent: its header (the name, its LLM and job; **Run it**, off with no job; rename; delete, not the
 * Assistant) and four tabs, named in `?tab=`.
 *
 * | Tab | Shows |
 * |---|---|
 * | Instructions | the instructions in the full editor, saved on **Save**; with no job, a policy to pick |
 * | Access | its job, what it may see and call, where it sends (`AccessTab`) |
 * | LLM and limits | the LLM, the fallback and the limits (`LlmTab`) |
 * | Runs | its runs (`RunsView`) |
 */

import { MarkdownEditorBlock } from "@invana/editor";
import { Field, FieldGroup, FieldLabel, Input } from "@invana/forms";
import {
	Alert,
	AlertDescription,
	AlertDialog,
	AlertDialogAction,
	AlertDialogCancel,
	AlertDialogContent,
	AlertDialogDescription,
	AlertDialogFooter,
	AlertDialogHeader,
	AlertDialogTitle,
	Badge,
	Button,
	Dialog,
	DialogContent,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	RecordHeader,
	Tabs,
	TabsList,
	TabsTrigger,
	Tooltip,
	TooltipContent,
	TooltipTrigger,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { EyeOff, Play } from "lucide-react";
import { useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router";
import { ago } from "@/app/ago";
import { useCrumbName } from "@/app/crumbNames";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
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

const TABS: { key: AgentTab; label: string }[] = [
	{ key: "instructions", label: "Instructions" },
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
	const navigate = useNavigate();
	const [params, setParams] = useSearchParams();
	const open = (TABS.find((t) => t.key === params.get("tab"))?.key ??
		"instructions") as AgentTab;
	const [running, setRunning] = useState(false);
	const [renaming, setRenaming] = useState(false);
	const [deleting, setDeleting] = useState(false);

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<RecordHeader
				variant="page"
				className="px-0"
				crumbs={[
					{ label: "Agents", onClick: () => navigate(agentPaths.agents()) },
					agent.name,
				]}
				chips={
					<>
						{agent.builtin && (
							<Badge variant="soft" size="sm" tone="info">
								the assistant · built in
							</Badge>
						)}
						<span className="text-muted-foreground text-sm">
							<span className="font-mono">
								{llmLabel(agent.connection, agent.llm)}
							</span>
							{" · "}
							{agent.job ? agent.job.name : "sees nothing"}
						</span>
					</>
				}
				actions={
					<>
						<Button size="sm" variant="ghost" onClick={() => setRenaming(true)}>
							Rename
						</Button>
						{!agent.builtin && (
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
										disabled={!agent.job}
										onClick={() => setRunning(true)}
									>
										<Play />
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
			<Tabs
				value={open}
				onValueChange={(next) =>
					setParams(next === "instructions" ? {} : { tab: next }, {
						replace: true,
					})
				}
			>
				<TabsList className="w-full justify-start">
					{TABS.map((t) => (
						<TabsTrigger
							key={t.key}
							value={t.key}
							count={
								t.key === "access"
									? (agent.job?.name ?? "sees nothing")
									: t.key === "runs"
										? agent.runs
										: undefined
							}
						>
							{t.label}
						</TabsTrigger>
					))}
				</TabsList>
			</Tabs>
			{open === "instructions" && <InstructionsTab agent={agent} />}
			{open === "access" && <AccessTab agent={agent} />}
			{open === "llm" && <LlmTab agent={agent} />}
			{open === "runs" && <RunsView agent={agent.id} />}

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

/** AGP-3: the instructions, and with no job, the warning and a policy to pick. */
function InstructionsTab({ agent }: { agent: Agent }) {
	const save = useSaveAgent(agent.id);
	const [draft, setDraft] = useState(agent.instructions);
	const dirty = draft !== agent.instructions;
	return (
		<div className="flex flex-col gap-4">
			{!agent.job && (
				<Alert tone="warning">
					<EyeOff aria-hidden />
					<AlertDescription>
						{agent.name} sees nothing. It can't read a model, open a file or
						call a tool, so Run it is off. Pick a policy for its job below.
					</AlertDescription>
				</Alert>
			)}
			<MarkdownEditorBlock
				aria-label="Instructions"
				value={draft}
				onChange={setDraft}
				version={`Instructions · saved ${ago(agent.updated_at)}`}
			/>
			<p className="text-muted-foreground text-sm">
				Sent after Invana's rules, before the task. Nothing here lifts a policy:
				“post to Slack” does nothing until its policy switches Slack on.
			</p>
			{save.error && (
				<p role="alert" className="text-sm text-destructive">
					{problemMessage(save.error)}
				</p>
			)}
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
			{!agent.job && <JobPicker agent={agent} />}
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
						{save.error && (
							<p role="alert" className="text-sm text-destructive">
								{problemMessage(save.error)}
							</p>
						)}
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
				{remove.error && (
					<p role="alert" className="text-sm text-destructive">
						{problemMessage(remove.error)}
					</p>
				)}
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
