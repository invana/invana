/**
 * Access › New policy: four steps (Models, Files, Tools, Name and attach); nothing is saved until the last.
 *
 * Opened with `?agent=` it starts from the engine's draft of that agent's instructions: each drafted row is
 * marked **suggested** with the words it came from, and no tool is switched on for the person. The last step
 * names it, sums it up, warns of a step the instructions ask for that will be refused, and offers to attach
 * it as that agent's job, and the policy remembers it was made for that agent. **Create** (and attach) needs a
 * fresh sign-in when it shows anything.
 *
 * | Step | Edits with |
 * |---|---|
 * | Models | `ModelChoices` + `ModelsEditor` |
 * | Files | `FilesEditor` |
 * | Tools | `ToolsEditor` |
 * | Name and attach | the name, the note, the summary and the agent to attach it to |
 */

import {
	Field,
	FieldLabel,
	Input,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import {
	Button,
	cn,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
	Tabs,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Check, Info, Shield, Sparkles, TriangleAlert } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { type Agent, type ProblemError, useAgents } from "@/agents/queries";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { ErrorAlert, Loading } from "@/app/states";
import { useConnections } from "@/connections/queries";
import { FilesEditor } from "./FilesEditor";
import { ModelChoices, ModelFieldsPanel } from "./ModelsEditor";
import { ChoiceList, modelLabel, StepPanel } from "./parts";
import { accessPaths } from "./paths";
import {
	type PolicyIn,
	type Suggestion,
	useCreatePolicy,
	useSuggestion,
} from "./queries";
import { ToolsEditor } from "./ToolsEditor";

const STEPS = ["Models", "Files", "Tools", "Name and attach"];

const BLANK: PolicyIn = {
	name: "",
	note: "",
	models: [],
	fields: [],
	records: [],
	paths: [],
	tools: [],
};

export function NewPolicyPage() {
	const [params] = useSearchParams();
	const agentId = params.get("agent") ?? "";
	const agents = useAgents();
	const suggestion = useSuggestion(agentId);
	const agent = agents.data?.find((a) => a.id === agentId);

	if (agentId && (suggestion.isPending || agents.isPending))
		return <Loading label="Drafting from the instructions…" />;
	if (agentId && (suggestion.isError || agents.isError))
		return (
			<div className="p-6">
				<ErrorAlert
					error={suggestion.error ?? agents.error}
					onRetry={() => suggestion.refetch()}
				/>
			</div>
		);
	return (
		<Wizard
			key={agentId}
			agent={agent}
			agents={agents.data ?? []}
			suggestion={agentId ? suggestion.data : undefined}
		/>
	);
}

function Wizard({
	agent,
	agents,
	suggestion,
}: {
	agent: Agent | undefined;
	agents: Agent[];
	suggestion: Suggestion | undefined;
}) {
	const navigate = useNavigate();
	const [step, setStep] = useState(0);
	const [draft, setDraft] = useState<PolicyIn>(() =>
		suggestion
			? {
					name: suggestion.name,
					note: suggestion.note,
					models: suggestion.models,
					fields: suggestion.fields,
					records: suggestion.records,
					paths: suggestion.paths,
					tools: suggestion.tools,
				}
			: BLANK,
	);
	const [attachIt, setAttachIt] = useState(!!agent);
	const why = suggestion?.why;
	const create = useCreatePolicy(suggestion ? agent?.id : undefined);
	const fresh = useFreshSignIn();
	const failed =
		create.error &&
		(create.error as ProblemError).code !== "auth.reauth_required"
			? create.error
			: undefined;
	const name = draft.name.trim();
	const last = step === STEPS.length - 1;

	const finish = () =>
		fresh
			// One call makes it and, when asked, attaches it as the agent's job: both happen, or neither.
			.run(
				async () =>
					(
						await create.mutateAsync({
							...draft,
							name,
							attach: attachIt && !!agent,
						})
					).id,
			)
			.then((id) => id && navigate(accessPaths.policy(id)))
			.catch(() => undefined);

	const levels = draft.fields.map((f) => f.level);
	const summary = [
		`${draft.models.length} ${draft.models.length === 1 ? "model" : "models"}`,
		`${levels.filter((l) => l === "readable").length} readable`,
		`${levels.filter((l) => l === "hidden").length} hidden`,
	].join(" · ");
	const paths = draft.paths.length;
	const toolsOn = draft.tools.filter((t) => t.on).length;
	const footer = [
		summary,
		paths ? `${paths} ${paths === 1 ? "path" : "paths"}` : "no files",
		`${toolsOn} ${toolsOn === 1 ? "tool" : "tools"} on`,
	][Math.min(step, 2)];

	return (
		<div className="flex h-full flex-col bg-card">
			<header className="flex min-h-[52px] shrink-0 flex-wrap items-center gap-2.5 border-b px-6 py-2.5">
				<Shield className="size-4 text-muted-foreground" aria-hidden />
				<h1 className="font-semibold text-[22px]">New policy</h1>
				<span className="text-muted-foreground text-sm">
					{agent ? `from ${agent.name}'s instructions · ` : ""}nothing is saved
					until the last step
				</span>
				<span className="flex-1" />
				<Select
					value={agent?.id ?? "blank"}
					onValueChange={(v) =>
						navigate(accessPaths.newPolicy(v === "blank" ? undefined : v))
					}
				>
					<SelectTrigger aria-label="Start from" className="w-80">
						<SelectValue />
					</SelectTrigger>
					<SelectContent>
						<SelectItem value="blank">Start from: nothing</SelectItem>
						{agents.map((a) => (
							<SelectItem key={a.id} value={a.id}>
								Start from: {a.name}'s instructions
							</SelectItem>
						))}
					</SelectContent>
				</Select>
			</header>
			<Tabs value={String(step)} onValueChange={(v) => setStep(Number(v))}>
				{/* The board's underline strip: the kit's Tabs has no such variant yet, so it is styled here. */}
				<TabsList className="h-control-lg w-full justify-start rounded-none border-b bg-card p-0 px-4">
					{STEPS.map((label, i) => (
						<TabsTrigger
							key={label}
							value={String(i)}
							className="h-control-lg gap-2 rounded-none px-3.5 data-[state=active]:bg-transparent data-[state=active]:font-semibold data-[state=active]:text-foreground data-[state=active]:shadow-[inset_0_-2px_0_var(--color-primary)] data-[state=active]:ring-0"
						>
							<StepMark n={i + 1} done={i < step} current={i === step} />
							<span>{label}</span>
						</TabsTrigger>
					))}
				</TabsList>
			</Tabs>

			<div className="min-h-0 flex-1 overflow-auto">
				<div className="flex flex-col gap-4 px-6 pt-4 pb-24">
					{step === 0 && (
						<>
							{suggestion && agent && (
								<Note icon={<Sparkles className="text-info" />}>
									Suggested from {agent.name}'s {suggestion.lines}{" "}
									{suggestion.lines === 1 ? "line" : "lines"}
									{suggestion.source === "names"
										? " by matching the names they spell out"
										: " by your drafting LLM"}
									. Change any.
								</Note>
							)}
							<div className="grid grid-cols-[400px_minmax(0,1fr)] items-start gap-5">
								<StepPanel
									title="1 · Which models · every Graph"
									hint="A model not picked is Hidden: not even its name is sent."
								>
									<ModelChoices value={draft} onChange={setDraft} why={why} />
								</StepPanel>
								<div className="flex min-w-0 flex-col gap-4">
									{draft.models.map((m) => (
										<ModelFieldsPanel
											key={`${m.graph}-${m.model}`}
											graph={m.graph}
											model={m.model}
											value={draft}
											onChange={setDraft}
											why={why}
										/>
									))}
									{draft.models.length === 0 && (
										<StepPanel title="2 · What it sees">
											<span className="text-muted-foreground text-sm">
												pick a model first
											</span>
										</StepPanel>
									)}
									<span className="text-muted-foreground text-sm">
										May change and Which records are on the policy's Models tab
										once it exists.
									</span>
								</div>
							</div>
						</>
					)}
					{step === 1 && (
						<>
							<FilesEditor value={draft} onChange={setDraft} layout="steps" />
							{agent && suggestion && draft.paths.length === 0 && (
								<Note icon={<Info />}>
									Nothing suggested: {agent.name}'s instructions read no files.
									Skip this step.
								</Note>
							)}
						</>
					)}
					{step === 2 && (
						<ToolsEditor
							value={draft}
							onChange={setDraft}
							layout="steps"
							why={why}
						/>
					)}
					{step === 3 && (
						<NameAndAttach
							draft={draft}
							onChange={setDraft}
							onEdit={setStep}
							agent={agent}
							attachIt={attachIt}
							onAttachIt={setAttachIt}
							toSwitchOn={suggestion?.to_switch_on ?? []}
						/>
					)}
					{failed && (
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(failed)}
						</p>
					)}
				</div>
			</div>

			<footer className="sticky bottom-0 flex shrink-0 items-center gap-2 border-t bg-card px-6 py-3">
				<span className="text-muted-foreground text-sm">
					{last ? "" : footer}
				</span>
				<span className="flex-1" />
				{step === 0 ? (
					<Button
						variant="ghost"
						size="sm"
						onClick={() => navigate(accessPaths.policies())}
					>
						Cancel
					</Button>
				) : (
					<Button variant="ghost" size="sm" onClick={() => setStep(step - 1)}>
						Back
					</Button>
				)}
				{last ? (
					<Button
						size="sm"
						disabled={!name || create.isPending}
						onClick={finish}
					>
						{attachIt && agent ? "Create and attach" : "Create"}
					</Button>
				) : (
					<Button size="sm" onClick={() => setStep(step + 1)}>
						Next
					</Button>
				)}
			</footer>
			{fresh.dialog}
		</div>
	);
}

/** A step's mark in the strip: its number, a tick once passed. */
function StepMark({
	n,
	done,
	current,
}: {
	n: number;
	done: boolean;
	current: boolean;
}) {
	return (
		<span
			aria-hidden
			className={cn(
				"inline-flex size-5 items-center justify-center rounded-full border text-xs",
				done && "border-success",
				current && "border-primary",
			)}
		>
			{done ? <Check className="size-3 text-success" /> : n}
		</span>
	);
}

/** One bordered line of help or warning above a step's panels. */
function Note({ icon, children }: { icon: ReactNode; children: ReactNode }) {
	return (
		<div className="flex items-start gap-2 border px-3 py-2 text-muted-foreground text-sm [&>svg]:size-3.5 [&>svg]:shrink-0">
			{icon}
			<span>{children}</span>
		</div>
	);
}

function NameAndAttach({
	draft,
	onChange,
	onEdit,
	agent,
	attachIt,
	onAttachIt,
	toSwitchOn,
}: {
	draft: PolicyIn;
	onChange: (next: PolicyIn) => void;
	onEdit: (step: number) => void;
	agent: Agent | undefined;
	attachIt: boolean;
	onAttachIt: (on: boolean) => void;
	/** `server/tool`: asked for by the instructions, left off. */
	toSwitchOn: string[];
}) {
	const connections = useConnections();
	const named = (id: string) =>
		connections.data?.find((c) => c.id === id)?.name ?? id;
	const servers = [...new Set(draft.tools.map((t) => t.connection_id))];
	const stillOff = toSwitchOn.filter(
		(k) =>
			!draft.tools.some(
				(t) => t.on && `${named(t.connection_id)}/${t.tool}` === k,
			),
	);
	const summary: { tab: string; covers: string; step: number }[] = [
		{
			tab: "Models",
			covers: draft.models.length
				? `${draft.models.map((m) => modelLabel(m.graph, m.model)).join(", ")} · other models Hidden`
				: "none: every model Hidden",
			step: 0,
		},
		{
			tab: "Files",
			covers: draft.paths.length
				? draft.paths
						.map(
							(p) =>
								`${named(p.connection_id)}: ${p.path} (${p.access.replace("_", " and ")})`,
						)
						.join(", ")
				: "none",
			step: 1,
		},
		{
			tab: "Tools",
			covers: servers.length
				? servers
						.map((s) => {
							const on = draft.tools.filter(
								(t) => t.connection_id === s && t.on,
							);
							return `${named(s)} · ${on.length ? on.map((t) => t.tool).join(", ") : "none switched on"}`;
						})
						.join("; ")
				: "none",
			step: 2,
		},
	];
	return (
		<div className="flex flex-col gap-4">
			<div className="grid grid-cols-2 gap-3">
				<Field>
					<FieldLabel htmlFor="policy-name">Name</FieldLabel>
					<Input
						id="policy-name"
						autoFocus
						maxLength={80}
						value={draft.name}
						onChange={(e) => onChange({ ...draft, name: e.target.value })}
					/>
				</Field>
				<Field>
					<FieldLabel htmlFor="policy-note">Note</FieldLabel>
					<Input
						id="policy-note"
						value={draft.note}
						onChange={(e) => onChange({ ...draft, note: e.target.value })}
					/>
				</Field>
			</div>
			<section className="flex flex-col gap-2">
				<h2 className="font-semibold">Summary</h2>
				<div className="overflow-x-auto border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead className="w-24" />
								<TableHead>What it covers</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{summary.map((s) => (
								<TableRow key={s.tab}>
									<TableCell className="font-semibold">{s.tab}</TableCell>
									<TableCell>
										{s.covers}{" "}
										<button
											type="button"
											className="text-info hover:text-foreground"
											onClick={() => onEdit(s.step)}
										>
											Edit
										</button>
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			</section>
			{agent && stillOff.length > 0 && (
				<Note icon={<TriangleAlert className="text-warning" />}>
					{agent.name}'s instructions ask for {stillOff.join(", ")}, which is
					off: that step will be refused until you switch it on.
				</Note>
			)}
			{agent && (
				<StepPanel title="Attach to">
					<ChoiceList
						empty=""
						choices={[
							{
								id: agent.id,
								label: agent.name,
								hint: [
									"agent · as its job",
									agent.connection && `sends to ${agent.connection}`,
									agent.job && `replacing ${agent.job.name}`,
								]
									.filter(Boolean)
									.join(" · "),
								checked: attachIt,
							},
						]}
						onToggle={(_, on) => onAttachIt(on)}
					/>
				</StepPanel>
			)}
		</div>
	);
}
