/**
 * New agent, in a modal: a name, instructions in the full editor, and the LLM it runs on. Only LLMs that
 * take tools are offered. It is made with no job, so it sees nothing until a policy is attached; the
 * agent's page opens next, on Instructions, to pick one.
 *
 *     <NewAgentDialog open={creating} onClose={() => setCreating(false)} />
 */

import { MarkdownEditorBlock } from "@invana/editor";
import { Field, FieldGroup, FieldLabel, Input } from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Eyebrow,
} from "@invana/ui";
import { EyeOff } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useProblemWords } from "@/app/Disconnected";
import { Note } from "@/app/pageParts";
import { ErrorAlert, Loading } from "@/app/states";
import { choiceKey, LlmTable } from "./parts";
import { agentPaths } from "./paths";
import { useCreateAgent, useLlmChoices } from "./queries";

export function NewAgentDialog({ onClose }: { onClose: () => void }) {
	const words = useProblemWords();
	const navigate = useNavigate();
	const llms = useLlmChoices();
	const create = useCreateAgent();
	const [name, setName] = useState("");
	const [instructions, setInstructions] = useState("");
	const [picked, setPicked] = useState<string | null>(null);

	const offered = llms.data?.filter((c) => c.tools) ?? [];
	const fallback = offered.find((c) => c.default) ?? offered[0];
	const key = picked ?? (fallback ? choiceKey(fallback) : "");
	const choice = offered.find((c) => choiceKey(c) === key);

	const submit = (e: React.FormEvent) => {
		e.preventDefault();
		create.mutate(
			{
				name: name.trim(),
				instructions,
				connection_id: choice?.connection_id ?? null,
				llm: choice?.llm ?? null,
				fallback_connection_id: null,
				fallback_llm: null,
				max_steps: null,
				max_tokens: null,
				max_run_tokens: null,
			},
			{ onSuccess: (agent) => navigate(agentPaths.agent(agent.id)) },
		);
	};

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent className="sm:max-w-[920px]">
				<DialogHeader>
					<DialogTitle>New agent</DialogTitle>
					<DialogDescription>
						Instructions and an LLM. Skills come later (beta).
					</DialogDescription>
				</DialogHeader>
				<form id="new-agent" onSubmit={submit}>
					<FieldGroup>
						<Field>
							<FieldLabel htmlFor="agent-name">Name</FieldLabel>
							<Input
								id="agent-name"
								className="font-mono"
								autoFocus
								maxLength={80}
								value={name}
								onChange={(e) => setName(e.target.value)}
							/>
						</Field>
						<Field>
							<Eyebrow>Instructions</Eyebrow>
							<MarkdownEditorBlock
								aria-label="Instructions"
								value={instructions}
								onChange={setInstructions}
								className="h-80 bg-background [&_.cm-editor]:h-80"
							/>
							<p className="text-muted-foreground text-sm">
								Plain words, as long as the job needs: what to find, what to do,
								what never to do. Markdown headings are fine.
							</p>
						</Field>
						<Field>
							<div className="flex items-baseline gap-2">
								<h2 className="font-semibold text-base">LLM</h2>
								<span className="text-muted-foreground text-sm">
									only LLMs that take tools are listed
								</span>
							</div>
							{llms.isPending ? (
								<Loading />
							) : llms.isError ? (
								<ErrorAlert error={llms.error} />
							) : offered.length === 0 ? (
								<p className="text-muted-foreground text-sm">
									No LLM that takes tools is set up. Add one in Connections,
									then come back.
								</p>
							) : (
								<LlmTable
									label="LLM"
									choices={llms.data}
									value={key}
									onChange={setPicked}
									footnote={false}
								/>
							)}
						</Field>
						<Note icon={<EyeOff />}>
							It will see nothing until a policy is attached: no data, no field
							names, no files, no tools. You set that up next.
						</Note>
						{create.error && (
							<p role="alert" className="text-sm text-destructive">
								{words(create.error)}
							</p>
						)}
					</FieldGroup>
				</form>
				<DialogFooter>
					<Button type="button" variant="ghost" onClick={onClose}>
						Cancel
					</Button>
					<Button
						type="submit"
						form="new-agent"
						disabled={!name.trim() || !choice || create.isPending}
					>
						Create agent
					</Button>
				</DialogFooter>
			</DialogContent>
		</Dialog>
	);
}
