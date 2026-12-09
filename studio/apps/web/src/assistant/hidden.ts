/**
 * What a policy keeps from the assistant's LLM, in the person's words, as the kit's `alert`: loud, named, with its
 * fix. Before the first question it is the banner above the composer (`banner`); in an answer, the block the engine
 * puts first (`inAnswer`). The LLM is never told what is hidden; the person always is.
 *
 *     composer.alerts = banner(session.hidden, { llm: "claude-sonnet", agent: "Model", graph: "landscape" });
 *
 * Every model hidden by one policy is one alert, `can't reach any model in landscape`. **Change the LLM** is offered
 * only when the engine names an in-use LLM whose cap covers every model the cap hides, and the cause names it.
 * An alert's actions carry what they act on, so the panel needs no lookup: `hidden-fix:<model>` writes Invana's
 * step adding the model at Metadata only, which then takes the banner's place with `fix-accept:<proposal>` and
 * `fix-reject:<proposal>`; `hidden-policy:<policy>` opens the policy; `hidden-llm` opens the agent's LLM setting;
 * `retry-turn` asks an answer's question again once nothing it was kept from is hidden. The engine's names are used
 * as they are.
 */
import type { AlertOptions } from "@invana/blocks";
import type { Hidden, HiddenFromLlm, ProposalOut } from "./queries";

export const HIDDEN_FIX = "hidden-fix";
export const FIX_ACCEPT = "fix-accept";
export const FIX_REJECT = "fix-reject";
export const HIDDEN_POLICY = "hidden-policy";
export const HIDDEN_LLM = "hidden-llm";
export const RETRY_TURN = "retry-turn";

/** Who the item is hidden from (the LLM for a cap, the agent for its job), and in which Graph. */
export interface HiddenFrom {
	llm: string;
	agent: string;
	graph: string;
}

type Llms = Hidden["llms"];

const named = (h: HiddenFromLlm) => (h.type ? `${h.model}.${h.type}` : h.model);
const who = (h: HiddenFromLlm, from: HiddenFrom) =>
	h.side === "cap" ? from.llm : from.agent;

/** The LLMs that would reach it, for a cap's cause: `qwen on lm-studio-secure can reach it.` */
function reachedBy(llms: Llms): string {
	if (!llms.length) return "";
	const [first, ...rest] = llms;
	const more = rest.length ? ` and ${rest.length} more` : "";
	return ` ${first.llm} on ${first.connection}${more} can reach it.`;
}

/** Fix and Open policy for a named policy; Change the LLM for a cap, when an LLM would reach it. */
function actions(
	h: HiddenFromLlm,
	llms: Llms,
	fix = true,
): AlertOptions["actions"] {
	const policy = h.policy_id;
	return [
		...(policy && fix
			? [
					{
						id: `${HIDDEN_FIX}:${h.model}`,
						label:
							h.side === "cap"
								? `Fix: add ${h.model} at Metadata only`
								: `Fix: add ${h.model} to its job`,
					},
				]
			: []),
		...(policy
			? [{ id: `${HIDDEN_POLICY}:${policy}`, label: "Open policy" }]
			: []),
		...(h.side === "cap" && llms.length
			? [{ id: HIDDEN_LLM, label: "Change the LLM" }]
			: []),
	];
}

/** Why it is hidden: the cap on the LLM's connection, or the agent's job. */
function cause(
	h: HiddenFromLlm,
	llms: Llms,
	what = "does not include it",
): string {
	if (h.side === "cap")
		return `${h.policy}, the cap on ${h.connection}, ${what}.${reachedBy(llms)}`;
	return h.policy
		? `Its job, ${h.policy}, ${what}.`
		: "It has no job, so it sees nothing.";
}

/** The open Fix of `h`, if one was written: Invana's step on the policy that hides it, adding its model. */
function fixFor(
	h: HiddenFromLlm,
	fixes: ProposalOut[],
): ProposalOut | undefined {
	return fixes.find(({ steps: [step] }) => {
		const models = (step?.args.models ?? []) as { model: string }[];
		return (
			step?.target.policy_id === h.policy_id &&
			models.some((m) => m.model === h.model)
		);
	});
}

/** An open Fix in the banner's place: the change, who wrote it, and Accept or Reject. */
function fixStep(h: HiddenFromLlm, fix: ProposalOut): AlertOptions {
	return {
		tone: "info",
		title: `Add ${h.model} to ${h.policy} at Metadata only?`,
		cause: `Written by Invana from this refusal. Accepting saves ${h.policy} after you sign in again.`,
		actions: [
			{ id: `${FIX_ACCEPT}:${fix.id}`, label: "Accept" },
			{ id: `${FIX_REJECT}:${fix.id}`, label: "Reject" },
		],
		code: "policy.change · invana",
	};
}

/**
 * The banner above the composer, before the first question and until it is fixed: one alert per hidden item, or
 * one for the whole Graph when one policy hides every model; an item with an open Fix shows the Fix instead.
 */
export function banner(
	hidden: Hidden,
	from: HiddenFrom,
	fixes: ProposalOut[] = [],
): AlertOptions[] {
	const [first] = hidden.items;
	const one = hidden.items.every(
		(h) => h.side === first?.side && h.policy_id === first?.policy_id,
	);
	if (first && hidden.every && one)
		return [
			{
				tone: "error",
				title: `${who(first, from)} can't reach any model in ${from.graph}.`,
				cause: cause(first, hidden.llms, "includes none of them"),
				actions: actions(first, hidden.llms, false),
				code: `access.hidden · ${first.side}`,
			},
		];
	return hidden.items.map((h) => {
		const fix = fixFor(h, fixes);
		if (fix) return fixStep(h, fix);
		return {
			tone: "error",
			title: `${who(h, from)} can't reach ${named(h)}.`,
			cause: cause(h, hidden.llms),
			actions: actions(h, hidden.llms),
			code: `access.hidden · ${h.side}`,
		};
	});
}

/**
 * The engine's `hidden` block, first in an answer: what this turn's reads could not use, one alert per item. Once
 * none of its models is in `hiddenNow`, the block offers Retry turn instead of its fixes.
 */
export function inAnswer(
	items: HiddenFromLlm[],
	from: Omit<HiddenFrom, "graph">,
	llms: Llms = [],
	hiddenNow?: string[],
): AlertOptions[] {
	if (hiddenNow && !items.some((h) => hiddenNow.includes(h.model)))
		return items.map((h) => ({
			tone: "info",
			title: `${named(h)} was hidden from ${h.side === "cap" ? from.llm : from.agent} when this was answered.`,
			cause: `${h.policy ?? "Its job"} includes it now.`,
			actions: [{ id: RETRY_TURN, label: "Retry turn" }],
			code: "access.hidden",
		}));
	return items.map((h) => ({
		tone: "error",
		title: `${named(h)} was hidden from ${h.side === "cap" ? from.llm : from.agent} by ${h.policy ?? "no job"} (${h.side}).`,
		cause: `This answer could not use it.${h.side === "cap" ? reachedBy(llms) : ""}`,
		actions: actions(h, llms),
		code: "access.hidden",
	}));
}

/** The model a Fix action names. */
export function fixOf(action: string): string | undefined {
	if (!action.startsWith(`${HIDDEN_FIX}:`)) return undefined;
	return action.slice(HIDDEN_FIX.length + 1);
}

/** The Fix proposal an Accept or Reject in the banner decides. */
export function fixDecisionOf(
	action: string,
): { proposal: string; action: "accept" | "reject" } | undefined {
	for (const [prefix, decided] of [
		[FIX_ACCEPT, "accept"],
		[FIX_REJECT, "reject"],
	] as const)
		if (action.startsWith(`${prefix}:`))
			return { proposal: action.slice(prefix.length + 1), action: decided };
	return undefined;
}
