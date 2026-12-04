/**
 * An agent › LLM and limits (AGP-5): each LLM with what its cap would let this agent get there, before
 * saving; the fallback (none by default, so the run fails when its LLM is down); and the limits. A limit
 * left blank is the person's own, and says what is in effect (`in_effect`). Saving a move to a Cloud LLM
 * (or a Cloud fallback) for an agent with a job asks for a fresh sign-in first.
 *
 * | Limit | Range | Column |
 * |---|---|---|
 * | tool calls in one run | 1–40 | `max_steps` |
 * | answer length | 256–32,000 tokens | `max_tokens` |
 * | tokens in one run | 1,000–10,000,000 | `max_run_tokens` |
 */

import {
	Field,
	FieldDescription,
	FieldLabel,
	Input,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import { Button, PanelBox } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useState } from "react";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { ErrorAlert, Loading } from "@/app/states";
import { choiceKey, LlmTable, llmLabel } from "./parts";
import { type Agent, agentIn, useLlmChoices, useSaveAgent } from "./queries";

const NONE = "none";

const LIMITS = [
	{ key: "max_steps", label: "Tool calls in one run", min: 1, max: 40 },
	{
		key: "max_tokens",
		label: "Answer length, in tokens",
		min: 256,
		max: 32_000,
	},
	{
		key: "max_run_tokens",
		label: "Tokens in one run",
		min: 1_000,
		max: 10_000_000,
		note: "a run stops at this; budgets are tokens, never money",
	},
] as const;

type LimitKey = (typeof LIMITS)[number]["key"];

const keyOf = (
	connection: string | null | undefined,
	llm: string | null | undefined,
) => (connection && llm ? choiceKey({ connection_id: connection, llm }) : "");

export function LlmTab({ agent }: { agent: Agent }) {
	const llms = useLlmChoices(agent.id);
	const save = useSaveAgent(agent.id);
	const fresh = useFreshSignIn();
	const saved = {
		llm: keyOf(agent.connection_id, agent.llm),
		fallback: keyOf(agent.fallback_connection_id, agent.fallback_llm) || NONE,
		limits: Object.fromEntries(
			LIMITS.map((l) => [l.key, agent[l.key]?.toString() ?? ""]),
		) as Record<LimitKey, string>,
	};
	const [draft, setDraft] = useState(saved);

	if (llms.isPending) return <Loading />;
	if (llms.isError) return <ErrorAlert error={llms.error} />;

	const offered = llms.data.filter((c) => c.tools);
	const find = (key: string) => offered.find((c) => choiceKey(c) === key);
	const llmKey =
		draft.llm ||
		choiceKey(offered.find((c) => c.default) ?? { connection_id: "", llm: "" });
	const invalid = LIMITS.some((l) => {
		const v = draft.limits[l.key];
		return (
			v !== "" &&
			(Number(v) < l.min || Number(v) > l.max || !Number.isInteger(Number(v)))
		);
	});
	const dirty = JSON.stringify(draft) !== JSON.stringify(saved);

	const submit = () => {
		const llm = find(draft.llm);
		const fallback = draft.fallback === NONE ? undefined : find(draft.fallback);
		const limit = (k: LimitKey) =>
			draft.limits[k] === "" ? null : Number(draft.limits[k]);
		const body = agentIn(agent, {
			connection_id: llm?.connection_id ?? null,
			llm: llm?.llm ?? null,
			fallback_connection_id: fallback?.connection_id ?? null,
			fallback_llm: fallback?.llm ?? null,
			max_steps: limit("max_steps"),
			max_tokens: limit("max_tokens"),
			max_run_tokens: limit("max_run_tokens"),
		});
		// A failed save shows as save.error; a Cloud move asks for a fresh sign-in first.
		void fresh.run(() => save.mutateAsync(body)).catch(() => undefined);
	};

	return (
		<div className="flex flex-col gap-4">
			<PanelBox
				title="LLM"
				aside={
					<span className="text-muted-foreground text-sm">
						picking one shows what its cap would let this agent get, before you
						save
					</span>
				}
			>
				<LlmTable
					label="LLM"
					choices={llms.data}
					value={llmKey}
					onChange={(llm) => setDraft({ ...draft, llm })}
					job={agent.job}
				/>
			</PanelBox>
			<PanelBox title="Falls back to">
				<Field>
					<Select
						value={draft.fallback}
						onValueChange={(fallback) => setDraft({ ...draft, fallback })}
					>
						<SelectTrigger aria-label="Falls back to" className="w-96">
							<SelectValue />
						</SelectTrigger>
						<SelectContent>
							<SelectItem value={NONE}>Nothing: the run fails</SelectItem>
							{offered
								.filter((c) => choiceKey(c) !== llmKey)
								.map((c) => (
									<SelectItem key={choiceKey(c)} value={choiceKey(c)}>
										{llmLabel(c.connection, c.llm)}
									</SelectItem>
								))}
						</SelectContent>
					</Select>
					<FieldDescription>
						{agent.fallback_connection
							? `When ${agent.connection ?? "its LLM"} is down, the run moves once to ${agent.fallback_connection}, which is checked against its own cap.`
							: `Nothing: the run fails when ${agent.connection ?? "its LLM"} is down. A fallback is checked against its own cap.`}
					</FieldDescription>
				</Field>
			</PanelBox>
			<PanelBox title="Limits">
				<div className="grid gap-4 sm:grid-cols-3">
					{LIMITS.map((l) => (
						<Field key={l.key}>
							<FieldLabel htmlFor={`limit-${l.key}`}>{l.label}</FieldLabel>
							<Input
								id={`limit-${l.key}`}
								type="number"
								min={l.min}
								max={l.max}
								placeholder={`yours: ${agent.in_effect[l.key]?.toLocaleString() ?? "no limit"}`}
								value={draft.limits[l.key]}
								onChange={(e) =>
									setDraft({
										...draft,
										limits: { ...draft.limits, [l.key]: e.target.value },
									})
								}
							/>
							<FieldDescription>
								{l.min.toLocaleString()}–{l.max.toLocaleString()}; blank: yours,
								in effect{" "}
								{agent.in_effect[l.key]?.toLocaleString() ?? "no limit"}
								{"note" in l ? `. ${l.note}` : ""}
							</FieldDescription>
						</Field>
					))}
				</div>
			</PanelBox>
			{save.error && (
				<p role="alert" className="text-sm text-destructive">
					{problemMessage(save.error)}
				</p>
			)}
			<div className="flex gap-2">
				<Button
					size="sm"
					disabled={!dirty || invalid || save.isPending}
					onClick={submit}
				>
					Save
				</Button>
				<Button
					size="sm"
					variant="outline"
					disabled={!dirty}
					onClick={() => setDraft(saved)}
				>
					Cancel
				</Button>
			</div>
			{fresh.dialog}
		</div>
	);
}
