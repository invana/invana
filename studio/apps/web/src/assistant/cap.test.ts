import { describe, expect, it } from "vitest";
import { capFixFor, capStep } from "./cap";
import { fixDecisionOf } from "./hidden";
import type { ProposalOut } from "./queries";

const PROBLEM = {
	code: "access.no_cap",
	detail: "Nothing is sent to ollama: it has no cap.",
	connection_id: "c1",
};
const FIX = {
	id: "f1",
	steps: [
		{
			kind: "cap.attach",
			target: {
				policy: "Metadata only",
				connection: "ollama",
				connection_id: "c1",
			},
		},
	],
} as unknown as ProposalOut;

describe("an LLM with no cap", () => {
	it("takes the banner's place with Accept and Reject once Invana's step is written", () => {
		expect(capFixFor(PROBLEM, [FIX])).toBe(FIX);
		const step = capStep(FIX);
		expect(step.title).toBe("Attach Metadata only as the cap of ollama?");
		expect(step.actions?.map((a) => fixDecisionOf(a.id))).toEqual([
			{ proposal: "f1", action: "accept" },
			{ proposal: "f1", action: "reject" },
		]);
	});

	it("is the problem again for another connection, another code, or no step", () => {
		expect(
			capFixFor({ ...PROBLEM, connection_id: "c2" }, [FIX]),
		).toBeUndefined();
		expect(
			capFixFor({ ...PROBLEM, code: "access.no_job" }, [FIX]),
		).toBeUndefined();
		expect(capFixFor(PROBLEM, [])).toBeUndefined();
	});
});
