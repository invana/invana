/**
 * An LLM provider's LLMs: each with its exact version, context, **Tools** (whether
 * it takes tools, so it can run the assistant), **In use** and,
 * once in use, the jobs it is the
 * default for; Loaded when it is in memory now (Ollama, LM Studio); Retired when
 * the provider no longer offers it. **Try** asks an
 * LLM in use one question and shows the answer with the
 * tokens it took. The default LLM for each job is in Settings › Assistant.
 * The engine records every call and counts every token; Studio only formats them.
 */

import {
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	useForm,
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
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useState } from "react";
import { useProblemWords } from "@/app/Disconnected";
import { ErrorAlert, Loading } from "@/app/states";
import { useMarked } from "./marked";
import {
	JOBS,
	type LlmInfo,
	useGenerate,
	useLlms,
	useSetLlms,
} from "./queries";
import { RowSwitch } from "./RowSwitch";

const count = new Intl.NumberFormat();

export function LlmsTab({ id, mark }: { id: string; mark?: string }) {
	return (
		<div className="flex flex-col gap-4">
			<Llms id={id} mark={mark} />
		</div>
	);
}

function Llms({ id, mark }: { id: string; mark?: string }) {
	const llms = useLlms(id);
	const marked = useMarked(llms.data);
	const set = useSetLlms(id);
	const [trying, setTrying] = useState<LlmInfo | null>(null);

	return (
		<Card>
			<CardHeader>
				<CardTitle>LLMs</CardTitle>
				<CardDescription>
					An LLM is called only once it is in use. Switch it on to let the
					assistant and Try call it.
				</CardDescription>
			</CardHeader>
			<CardContent className="flex flex-col gap-3">
				{(llms.error || set.error) && (
					<ErrorAlert error={llms.error ?? set.error} />
				)}
				{llms.isPending ? (
					<Loading />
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
								<TableHead>Used by</TableHead>
								<TableHead className="text-right" />
							</TableRow>
						</TableHeader>
						<TableBody>
							{(llms.data ?? []).map((llm) => (
								<TableRow
									key={llm.id}
									ref={mark === llm.id ? marked : undefined}
									className={mark === llm.id ? "bg-accent" : ""}
								>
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
										<RowSwitch
											label={`${llm.id} in use`}
											checked={llm.in_use}
											disabled={set.isPending || llm.retired}
											onChange={(on) =>
												set.mutate({ [llm.id]: { in_use: on } })
											}
										/>
									</TableCell>
									<TableCell className="text-muted-foreground">
										{llm.used_by.length
											? llm.used_by.map((job) => JOBS[job]).join(", ")
											: "—"}
									</TableCell>
									<TableCell className="text-right">
										<Button
											size="sm"
											variant="outline"
											disabled={!llm.in_use}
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
	const words = useProblemWords();
	const generate = useGenerate(id);
	const form = useForm<FieldValues>({ defaultValues: { ask: { prompt: "" } } });
	const prompt = (form.watch("ask.prompt") as string) ?? "";

	const submit = form.handleSubmit(() =>
		generate.mutate({ llm: llm.id, prompt, maxTokens: 512 }),
	);
	const answer = generate.data;

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent className="sm:max-w-xl">
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>Try {llm.id}</DialogTitle>
								<DialogDescription>
									One question, answered in up to 512 tokens. The call is
									recorded with its tokens.
								</DialogDescription>
							</DialogHeader>
							<FormField.ObjectField
								control={form.control}
								name="ask"
								fields={[
									{
										name: "prompt",
										type: "textarea",
										label: "Prompt",
										colSpan: 2,
										rules: { required: "Ask something." },
									},
								]}
								labelPosition="top"
								columns={2}
							/>
							{generate.error && (
								<p role="alert" className="text-destructive">
									{words(generate.error)}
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
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
