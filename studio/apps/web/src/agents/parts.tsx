/**
 * The pieces every Agents page shares, each a composition of kit parts.
 *
 * | Piece | Shows |
 * |---|---|
 * | `JobChip` | the agent's job (a policy), or **Sees nothing** when it has none |
 * | `llmLabel` | `provider · LLM`, or the person's default when the agent names none |
 * | `LlmTable` | the LLMs to pick from: Private or Cloud, the cap, and with an agent what it would get there |
 * | `gets` | what an LLM's cap lets an agent get, in words |
 * | `ownLlm` | the LLM an agent runs on, among its choices: its own, else the person's default |
 * | `STEP_KINDS` · `kindLabel` | a step's kind, in words: `LLM call`, `file read` |
 * | `StepKind` | a step's kind drawn: icon and name in its colour, red when refused |
 * | `LIMITED_BY` | the side that limited a field, path or tool, in words |
 */

import { RadioGroup, RadioGroupItem } from "@invana/forms";
import {
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import {
	Ban,
	Database,
	FilePen,
	FileText,
	type LucideIcon,
	Sparkles,
	Undo2,
	Wrench,
} from "lucide-react";
import { Named, PlaceTag, SeesNothingTag } from "@/access/parts";
import { PolicyName } from "@/app/pageParts";
import type { Agent, LlmChoice, RunStep } from "./queries";

/** Every kind of step, in the order a filter lists them. */
export const STEP_KINDS: { value: RunStep["kind"]; label: string }[] = [
	{ value: "llm", label: "LLM call" },
	{ value: "query", label: "query" },
	{ value: "tool", label: "tool call" },
	{ value: "file_read", label: "file read" },
	{ value: "file_write", label: "file write" },
	{ value: "file_undo", label: "file undo" },
];

export const kindLabel = (kind: RunStep["kind"]) =>
	STEP_KINDS.find((k) => k.value === kind)?.label ?? kind;

const KIND_LOOK: Record<RunStep["kind"], { icon: LucideIcon; color: string }> =
	{
		llm: { icon: Sparkles, color: "text-data-aqua" },
		query: { icon: Database, color: "text-success" },
		tool: { icon: Wrench, color: "text-info" },
		file_read: { icon: FileText, color: "text-foreground" },
		file_write: { icon: FilePen, color: "text-warning" },
		file_undo: { icon: Undo2, color: "text-muted-foreground" },
	};

/** A step's kind as the boards draw it: its icon and name in the kind's colour; a refused step in red, as "refused". */
export function StepKind({
	kind,
	refused,
}: {
	kind: RunStep["kind"];
	refused?: boolean;
}) {
	const look = KIND_LOOK[kind] ?? KIND_LOOK.file_undo;
	const Icon = refused ? Ban : look.icon;
	return (
		<span
			className={`inline-flex items-center gap-1.5 whitespace-nowrap ${refused ? "text-destructive" : look.color}`}
		>
			<Icon className="size-3 shrink-0" aria-hidden />
			{refused ? "refused" : kindLabel(kind)}
		</span>
	);
}

/** Which side limited what an agent gets: its job, the destination's cap, what people see, or Settings. */
export const LIMITED_BY: Record<string, string> = {
	job: "its job",
	cap: "the cap",
	people: "people's settings",
	settings: "settings",
};

/** The agent's job, or Sees nothing: it reads no model, opens no file and calls no tool. */
export function JobChip({
	job,
	onOpen,
}: {
	job: Agent["job"];
	onOpen?: () => void;
}) {
	if (!job) return <SeesNothingTag />;
	return <PolicyName name={job.name} onOpen={onOpen} />;
}

/** `ollama-home · llama3.1:70b`; an agent with none runs on the person's assistant default. */
export function llmLabel(
	connection: string | null | undefined,
	llm: string | null | undefined,
): string {
	return connection && llm ? `${connection} · ${llm}` : "your default LLM";
}

/** A choice's key, for the radio group: an LLM is its provider and its name. */
export const choiceKey = (c: { connection_id: string; llm: string }) =>
	`${c.connection_id}|${c.llm}`;

/** The LLM the agent runs on, among `choices`: the one it names, else the person's default. */
export function ownLlm(
	agent: Pick<Agent, "connection_id" | "llm">,
	choices: LlmChoice[] | undefined,
): LlmChoice | undefined {
	return choices?.find(
		(c) =>
			c.tools &&
			(agent.connection_id
				? c.connection_id === agent.connection_id && c.llm === agent.llm
				: c.default),
	);
}

/** What a destination's cap lets this agent get there, in words; `job` names the agent's policy. */
export function gets(
	choice: Pick<LlmChoice, "gets" | "held">,
	job: string | undefined,
): string {
	switch (choice.gets) {
		case "all":
			return `all of ${job ?? "its job"}`;
		case "some": {
			const held = choice.held;
			const fields = held?.fields.join(", ") ?? "";
			const more = held?.more_fields ? ` and ${held.more_fields} more` : "";
			return fields
				? `some of ${job ?? "its job"}: not ${fields}${more}`
				: `some of ${job ?? "its job"}`;
		}
		case "no_values":
			return "no values: it can't do its job";
		case "nothing":
			return "nothing";
		default:
			return "—";
	}
}

/** The colour of what an agent would get: all is success, part of it a warning, no values or nothing destructive. */
export const getsTone = (g: LlmChoice["gets"]) =>
	g === "all"
		? "text-success"
		: g === "some"
			? "text-warning"
			: "text-destructive";

/**
 * The LLMs to pick from, one radio row each. Only those that take tools are offered: an agent reads the
 * Graph through tools. With `job` set (an agent's page) each row says where the LLM is (Private or Cloud) and
 * what that agent would get there; without it (a new agent) the cap column says what a cap is.
 */
export function LlmTable({
	choices,
	value,
	onChange,
	job,
	label,
	footnote = true,
}: {
	choices: LlmChoice[];
	value: string;
	onChange: (key: string) => void;
	/** The agent's job: shows the "would get" column. Null: the agent has none, so it gets nothing anywhere. */
	job?: Agent["job"];
	label: string;
	/** Says under the table that only LLMs taking tools are listed; off where a heading says it. */
	footnote?: boolean;
}) {
	const offered = choices.filter((c) => c.tools);
	const showGets = job !== undefined;
	return (
		<RadioGroup value={value} onValueChange={onChange} aria-label={label}>
			<div className="border">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead className="w-8" />
							<TableHead>LLM</TableHead>
							{showGets && <TableHead>Where</TableHead>}
							<TableHead>
								{showGets
									? "Its cap"
									: "Its cap: the most that may be sent there"}
							</TableHead>
							{showGets && (
								<TableHead>What this agent would get there</TableHead>
							)}
						</TableRow>
					</TableHeader>
					<TableBody>
						{offered.map((c) => {
							const key = choiceKey(c);
							const id = `llm-${key}`;
							return (
								<TableRow
									key={key}
									data-state={value === key ? "selected" : undefined}
								>
									<TableCell>
										<RadioGroupItem id={id} value={key} />
									</TableCell>
									<TableCell>
										<label htmlFor={id}>
											<Named
												icon={<Sparkles aria-hidden />}
												name={llmLabel(c.connection, c.llm)}
												kind={c.default ? "LLM · your default" : "LLM"}
											/>
										</label>
									</TableCell>
									{showGets && (
										<TableCell>
											<PlaceTag isPrivate={c.private} />
										</TableCell>
									)}
									<TableCell>
										{c.cap ? (
											<PolicyName name={c.cap} />
										) : (
											<span className="inline-flex items-center gap-2">
												<SeesNothingTag />
												<span className="text-muted-foreground text-sm">
													no cap yet: nothing may be sent
												</span>
											</span>
										)}
									</TableCell>
									{showGets && (
										<TableCell
											className={`text-sm ${job ? getsTone(c.gets) : "text-destructive"}`}
										>
											{job ? gets(c, job.name) : "nothing: it has no job"}
										</TableCell>
									)}
								</TableRow>
							);
						})}
					</TableBody>
				</Table>
			</div>
			{footnote && offered.length < choices.length && (
				<p className="text-muted-foreground text-sm">
					Only LLMs that take tools are listed.
				</p>
			)}
		</RadioGroup>
	);
}
