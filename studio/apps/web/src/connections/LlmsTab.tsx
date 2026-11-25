/**
 * An LLM provider's LLMs: each with its exact version, context, **Tools** (whether
 * it takes tools, so it can run the assistant), **In use** and,
 * once in use, a switch per role, which admins change; the jobs it is the
 * default for; Loaded when it is in memory now (Ollama, LM Studio); Retired when
 * the provider no longer offers it. **Try** asks an
 * LLM in use for the caller's role one question and shows the answer with the
 * tokens it took. Below, **Defaults**: the default LLM for each job, picked
 * from the LLMs in use on every provider. The engine records every call and
 * counts every token; Studio only formats them.
 */

import {
	Label,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
	Switch,
	Textarea,
} from "@invana/forms";
import {
	Badge,
	Button,
	Card,
	CardContent,
	CardDescription,
	CardHeader,
	CardTitle,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Spinner,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useAuth } from "@invana-studio/auth";
import { type FormEvent, useState } from "react";
import {
	type Job,
	type LlmChoice,
	type LlmInfo,
	type Role,
	useGenerate,
	useLlmDefaults,
	useLlms,
	useSetLlmDefault,
	useSetLlms,
} from "./queries";

const ROLES: { role: Role; title: string }[] = [
	{ role: "analyst", title: "Analysts" },
	{ role: "modeller", title: "Modellers" },
	{ role: "admin", title: "Admins" },
];

const JOBS: Record<Job, string> = {
	assistant: "Assistant",
	draft_models: "Drafting models",
	explain_queries: "Explaining queries",
};

const count = new Intl.NumberFormat();
const NONE = "none";

export function LlmsTab({ id, admin }: { id: string; admin: boolean }) {
	return (
		<div className="flex flex-col gap-4">
			<Llms id={id} admin={admin} />
			<Defaults admin={admin} />
		</div>
	);
}

function Llms({ id, admin }: { id: string; admin: boolean }) {
	const llms = useLlms(id);
	const set = useSetLlms(id);
	const { user } = useAuth();
	const [trying, setTrying] = useState<LlmInfo | null>(null);

	const toggleRole = (llm: LlmInfo, role: Role, on: boolean) => {
		const roles = ROLES.map((r) => r.role).filter((r) =>
			r === role ? on : llm.roles[r],
		);
		set.mutate({ [llm.id]: { in_use: true, roles } });
	};

	return (
		<Card>
			<CardHeader>
				<CardTitle>LLMs</CardTitle>
				<CardDescription>
					An LLM is called only once it is in use; switched on, every role may
					call it until a switch is turned off.
				</CardDescription>
			</CardHeader>
			<CardContent className="flex flex-col gap-3">
				{(llms.error || set.error) && (
					<p role="alert" className="text-destructive">
						{problemMessage(llms.error ?? set.error)}
					</p>
				)}
				{llms.isPending ? (
					<div className="flex justify-center p-8">
						<Spinner />
					</div>
				) : llms.data?.length === 0 ? (
					<p className="text-muted-foreground">This provider offers no LLMs.</p>
				) : (
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>LLM</TableHead>
								<TableHead>Context</TableHead>
								<TableHead>Tools</TableHead>
								<TableHead>In use</TableHead>
								{ROLES.map((r) => (
									<TableHead key={r.role}>{r.title.slice(0, -1)}</TableHead>
								))}
								<TableHead>Used by</TableHead>
								<TableHead className="text-right" />
							</TableRow>
						</TableHeader>
						<TableBody>
							{(llms.data ?? []).map((llm) => (
								<TableRow key={llm.id}>
									<TableCell>
										<div className="flex items-center gap-2">
											<span className="font-medium">{llm.title}</span>
											{llm.retired && <Badge tone="warning">Retired</Badge>}
											{llm.loaded && <Badge tone="success">Loaded</Badge>}
										</div>
										{llm.title !== llm.id && (
											<div className="text-muted-foreground">{llm.id}</div>
										)}
									</TableCell>
									<TableCell>
										{llm.context_tokens == null
											? "—"
											: `${count.format(llm.context_tokens)} tokens`}
									</TableCell>
									<TableCell
										title={
											llm.tools
												? "Takes tools: it can run the assistant"
												: "Takes no tools: it cannot run the assistant"
										}
									>
										{llm.tools ? "Yes" : "No"}
									</TableCell>
									<TableCell>
										<Switch
											aria-label={`${llm.id} in use`}
											checked={llm.in_use}
											disabled={!admin || set.isPending || llm.retired}
											onCheckedChange={(on) =>
												set.mutate({ [llm.id]: { in_use: on } })
											}
										/>
									</TableCell>
									{ROLES.map((r) => (
										<TableCell key={r.role}>
											<Switch
												aria-label={`${llm.id} for ${r.title}`}
												checked={llm.roles[r.role]}
												disabled={!admin || set.isPending || !llm.in_use}
												onCheckedChange={(on) => toggleRole(llm, r.role, on)}
											/>
										</TableCell>
									))}
									<TableCell className="text-muted-foreground">
										{llm.used_by.length
											? llm.used_by.map((job) => JOBS[job]).join(", ")
											: "—"}
									</TableCell>
									<TableCell className="text-right">
										<Button
											size="sm"
											variant="outline"
											disabled={!(user && llm.in_use && llm.roles[user.role])}
											aria-label={`Try ${llm.id}`}
											onClick={() => setTrying(llm)}
										>
											Try
										</Button>
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				)}
			</CardContent>
			{trying && <Try id={id} llm={trying} onClose={() => setTrying(null)} />}
		</Card>
	);
}

function Try({
	id,
	llm,
	onClose,
}: {
	id: string;
	llm: LlmInfo;
	onClose: () => void;
}) {
	const generate = useGenerate(id);
	const [prompt, setPrompt] = useState("");

	const submit = (event: FormEvent) => {
		event.preventDefault();
		generate.mutate({ llm: llm.id, prompt, maxTokens: 512 });
	};
	const answer = generate.data;

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent className="sm:max-w-xl">
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>Try {llm.id}</DialogTitle>
						<DialogDescription>
							One question, answered in up to 512 tokens. The call is recorded
							with its tokens.
						</DialogDescription>
					</DialogHeader>
					<div className="space-y-2">
						<Label htmlFor="llm-prompt">Prompt</Label>
						<Textarea
							id="llm-prompt"
							value={prompt}
							onChange={(e) => setPrompt(e.target.value)}
							required
						/>
					</div>
					{generate.error && (
						<p role="alert" className="text-destructive">
							{problemMessage(generate.error)}
						</p>
					)}
					{answer && (
						<section
							aria-label="Answer"
							className="flex flex-col gap-2 rounded-md border border-border p-3"
						>
							<p className="whitespace-pre-wrap">{answer.text || "—"}</p>
							<p className="text-muted-foreground">
								{count.format(answer.tokens_in)} tokens in ·{" "}
								{count.format(answer.tokens_out)} tokens out
								{answer.stop === "max_tokens" && " · stopped at the limit"}
								{answer.stop === "refusal" && " · declined"}
							</p>
						</section>
					)}
					<DialogFooter>
						<Button type="button" variant="outline" onClick={onClose}>
							Close
						</Button>
						<Button type="submit" disabled={generate.isPending || !prompt}>
							{generate.isPending ? "Asking…" : "Ask"}
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}

function key(choice: LlmChoice): string {
	return `${choice.connection_id}/${choice.llm}`;
}

function Defaults({ admin }: { admin: boolean }) {
	const defaults = useLlmDefaults();
	const set = useSetLlmDefault();
	const data = defaults.data;

	return (
		<Card>
			<CardHeader>
				<CardTitle>Defaults</CardTitle>
				<CardDescription>
					The LLM each job uses unless a World or an agent picks its own; any
					LLM in use on any provider.
				</CardDescription>
			</CardHeader>
			<CardContent className="flex flex-col gap-3">
				{(defaults.error || set.error) && (
					<p role="alert" className="text-destructive">
						{problemMessage(defaults.error ?? set.error)}
					</p>
				)}
				{data &&
					(Object.keys(JOBS) as Job[]).map((job) => {
						const picked = data.defaults[job];
						return (
							<div key={job} className="flex items-center gap-3">
								<Label htmlFor={`default-${job}`} className="w-48">
									{JOBS[job]}
								</Label>
								<Select
									value={picked ? key(picked) : NONE}
									disabled={!admin || set.isPending}
									onValueChange={(value) =>
										set.mutate({
											job,
											choice:
												data.choices.find((c) => key(c) === value) ?? null,
										})
									}
								>
									<SelectTrigger id={`default-${job}`} className="w-80">
										<SelectValue />
									</SelectTrigger>
									<SelectContent>
										<SelectItem value={NONE}>None</SelectItem>
										{data.choices.map((c) => (
											<SelectItem key={key(c)} value={key(c)}>
												{c.llm} · {c.connection}
											</SelectItem>
										))}
									</SelectContent>
								</Select>
							</div>
						);
					})}
			</CardContent>
		</Card>
	);
}
