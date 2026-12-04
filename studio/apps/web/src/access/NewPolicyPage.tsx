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
	Checkbox,
	Field,
	FieldGroup,
	FieldLabel,
	Input,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
	Textarea,
} from "@invana/forms";
import {
	Alert,
	AlertDescription,
	Button,
	StepList,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { TriangleAlert } from "lucide-react";
import { useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { type Agent, type ProblemError, useAgents } from "@/agents/queries";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading } from "@/app/states";
import { useConnections } from "@/connections/queries";
import { FilesEditor } from "./FilesEditor";
import { ModelChoices, ModelsEditor } from "./ModelsEditor";
import { modelLabel } from "./parts";
import { accessPaths } from "./paths";
import {
	type PolicyIn,
	type Suggestion,
	useAttach,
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
	const attach = useAttach();
	const fresh = useFreshSignIn();
	// Made once: a fresh sign-in asked for by the attach repeats the act, never the create.
	const made = useRef<string | null>(null);
	const failed = [create.error, attach.error].find(
		(e) => e && (e as ProblemError).code !== "auth.reauth_required",
	);
	const name = draft.name.trim();
	const last = step === STEPS.length - 1;

	const finish = () =>
		fresh
			.run(async () => {
				made.current ??= (await create.mutateAsync({ ...draft, name })).id;
				if (attachIt && agent)
					await attach.mutateAsync({
						policy: made.current,
						to: { agent_id: agent.id },
					});
				return made.current;
			})
			.then((id) => id && navigate(accessPaths.policy(id)))
			.catch(() => undefined);

	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title={
					agent ? `New policy from ${agent.name}'s instructions` : "New policy"
				}
				lead="nothing is saved until the last step"
				actions={
					<Select
						value={agent?.id ?? "blank"}
						onValueChange={(v) =>
							navigate(accessPaths.newPolicy(v === "blank" ? undefined : v))
						}
					>
						<SelectTrigger aria-label="Start from" className="w-72">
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
				}
			/>
			<StepList
				orientation="horizontal"
				steps={STEPS.map((label, i) => ({
					id: String(i),
					label,
					state: i < step ? "done" : i === step ? "current" : "todo",
				}))}
				onPick={(id) => setStep(Number(id))}
			/>

			{step === 0 && (
				<div className="flex flex-col gap-4">
					{suggestion && agent && (
						<Alert>
							<AlertDescription>
								Suggested from {agent.name}'s instructions
								{suggestion.source === "names"
									? " by matching the names they spell out"
									: " by your drafting LLM"}
								. Change any.
							</AlertDescription>
						</Alert>
					)}
					<section className="flex flex-col gap-2">
						<h2 className="font-semibold">
							1 · Which models · every Graph{" "}
							<span className="font-normal text-muted-foreground text-sm">
								A model not picked is Hidden: not even its name is sent.
							</span>
						</h2>
						<ModelChoices value={draft} onChange={setDraft} why={why} />
					</section>
					{draft.models.length > 0 && (
						<section className="flex flex-col gap-2">
							<h2 className="font-semibold">2 · What it sees</h2>
							<ModelsEditor value={draft} onChange={setDraft} why={why} />
							<p className="text-muted-foreground text-sm">
								Which records are on the policy's Models tab once it exists.
							</p>
						</section>
					)}
				</div>
			)}
			{step === 1 && (
				<FilesEditor value={draft} onChange={setDraft} layout="steps" />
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
			<div className="flex justify-end gap-2 border-t pt-4">
				{step === 0 ? (
					<Button
						variant="outline"
						onClick={() => navigate(accessPaths.policies())}
					>
						Cancel
					</Button>
				) : (
					<Button variant="outline" onClick={() => setStep(step - 1)}>
						Back
					</Button>
				)}
				{last ? (
					<Button
						disabled={!name || create.isPending || attach.isPending}
						onClick={finish}
					>
						{attachIt && agent ? "Create and attach" : "Create"}
					</Button>
				) : (
					<Button onClick={() => setStep(step + 1)}>Next</Button>
				)}
			</div>
			{fresh.dialog}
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
			<FieldGroup>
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
					<Textarea
						id="policy-note"
						rows={2}
						value={draft.note}
						onChange={(e) => onChange({ ...draft, note: e.target.value })}
					/>
				</Field>
			</FieldGroup>
			<div className="border">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead className="w-24" />
							<TableHead>What it covers</TableHead>
							<TableHead className="w-20" />
						</TableRow>
					</TableHeader>
					<TableBody>
						{summary.map((s) => (
							<TableRow key={s.tab}>
								<TableCell className="font-semibold">{s.tab}</TableCell>
								<TableCell>{s.covers}</TableCell>
								<TableCell className="text-right">
									<Button
										size="sm"
										variant="ghost"
										onClick={() => onEdit(s.step)}
									>
										Edit
									</Button>
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			</div>
			{agent && stillOff.length > 0 && (
				<Alert tone="warning">
					<TriangleAlert aria-hidden />
					<AlertDescription>
						{agent.name}'s instructions ask for {stillOff.join(", ")}, which is
						off: that step will be refused until you switch it on.
					</AlertDescription>
				</Alert>
			)}
			{agent && (
				<section className="flex flex-col gap-2">
					<h2 className="font-semibold">Attach to</h2>
					<span className="flex items-center gap-2">
						<Checkbox
							id="attach-agent"
							checked={attachIt}
							onCheckedChange={(on) => onAttachIt(on === true)}
						/>
						<label htmlFor="attach-agent" className="font-medium">
							{agent.name}
						</label>
						<span className="text-muted-foreground text-sm">
							agent · as its job
							{agent.job ? `, replacing ${agent.job.name}` : ""}
						</span>
					</span>
				</section>
			)}
		</div>
	);
}
