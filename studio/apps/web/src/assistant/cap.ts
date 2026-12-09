/**
 * An LLM with no cap, in the person's words, as the kit's `alert`: **Attach a cap** writes Invana's step attaching
 * Metadata only to its connection, which then takes the banner's place with Accept and Reject (ids as `hidden.ts`
 * words them). No LLM is asked, and nothing is attached until the person accepts.
 *
 *     composer.alerts = problems.map((p) => capFixFor(p, fixes) ? capStep(capFixFor(p, fixes)) : problemAlert(p));
 */
import type { AlertOptions } from "@invana/blocks";
import type { ProblemLike } from "@/app/problems";
import { FIX_ACCEPT, FIX_REJECT } from "./hidden";
import type { ProposalOut } from "./queries";

/** The open Fix that caps the connection `problem` names, if one was written. */
export function capFixFor(
	problem: ProblemLike,
	fixes: ProposalOut[],
): ProposalOut | undefined {
	if (problem.code !== "access.no_cap" || !problem.connection_id)
		return undefined;
	return fixes.find(
		({ steps: [step] }) =>
			step?.kind === "cap.attach" &&
			step.target.connection_id === problem.connection_id,
	);
}

/** An open Fix in the banner's place: the change, who wrote it, and Accept or Reject. */
export function capStep(fix: ProposalOut): AlertOptions {
	const { policy, connection } = fix.steps[0].target as {
		policy: string;
		connection: string;
	};
	return {
		tone: "info",
		title: `Attach ${policy} as the cap of ${connection}?`,
		cause:
			"Written by Invana from this refusal. Only names and kinds would be sent, never a value. A Cloud LLM asks you to sign in again to accept.",
		actions: [
			{ id: `${FIX_ACCEPT}:${fix.id}`, label: "Accept" },
			{ id: `${FIX_REJECT}:${fix.id}`, label: "Reject" },
		],
		code: "cap.attach · invana",
	};
}
