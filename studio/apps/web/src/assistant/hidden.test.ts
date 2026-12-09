import { describe, expect, it } from "vitest";
import {
	banner,
	fixDecisionOf,
	fixOf,
	HIDDEN_LLM,
	inAnswer,
	RETRY_TURN,
} from "./hidden";
import type { ProposalOut } from "./queries";

const CAP = {
	model: "Landscape",
	side: "cap" as const,
	policy: "Cloud safe",
	policy_id: "p1",
	connection: "rrmerugu-api-key",
};
const FROM = { llm: "Claude", agent: "Model", graph: "landscape" };
const LOCAL = { connection_id: "c2", connection: "lm-studio", llm: "qwen" };

describe("what a policy keeps from the LLM", () => {
	it("names the model, the cap and the LLM that would reach it, with Fix first", () => {
		const [alert] = banner({ items: [CAP], every: false, llms: [LOCAL] }, FROM);
		expect(alert.title).toBe("Claude can't reach Landscape.");
		expect(alert.cause).toBe(
			"Cloud safe, the cap on rrmerugu-api-key, does not include it. qwen on lm-studio can reach it.",
		);
		expect(alert.actions?.map((a) => a.label)).toEqual([
			"Fix: add Landscape at Metadata only",
			"Open policy",
			"Change the LLM",
		]);
		expect(fixOf(alert.actions?.[0].id ?? "")).toBe("Landscape");
	});

	it("says every model in one alert, and offers no LLM change when no LLM would reach it", () => {
		const items = [CAP, { ...CAP, model: "Finance" }];
		const alerts = banner({ items, every: true, llms: [] }, FROM);
		expect(alerts.map((a) => a.title)).toEqual([
			"Claude can't reach any model in landscape.",
		]);
		expect(alerts[0].cause).toBe(
			"Cloud safe, the cap on rrmerugu-api-key, includes none of them.",
		);
		expect(alerts[0].actions?.some((a) => a.id === HIDDEN_LLM)).toBe(false);
	});

	it("names the agent for its job, and nothing when nothing is hidden", () => {
		const job = { ...CAP, side: "job" as const, policy: "Metadata only" };
		const [alert] = banner({ items: [job], every: false, llms: [] }, FROM);
		expect(alert.title).toBe("Model can't reach Landscape.");
		expect(inAnswer([job], FROM)[0].title).toBe(
			"Landscape was hidden from Model by Metadata only (job).",
		);
		expect(banner({ items: [], every: false, llms: [] }, FROM)).toEqual([]);
	});

	it("shows an open Fix in the banner's place, and Retry turn once the model is reached", () => {
		const fix = {
			id: "f1",
			steps: [
				{
					target: { policy_id: "p1" },
					args: { models: [{ graph: "landscape", model: "Landscape" }] },
				},
			],
		} as unknown as ProposalOut;
		const [step] = banner({ items: [CAP], every: false, llms: [] }, FROM, [
			fix,
		]);
		expect(step.title).toBe("Add Landscape to Cloud safe at Metadata only?");
		expect(step.actions?.map((a) => fixDecisionOf(a.id))).toEqual([
			{ proposal: "f1", action: "accept" },
			{ proposal: "f1", action: "reject" },
		]);
		expect(
			inAnswer([CAP], FROM, [], ["Landscape"])[0].actions?.[0].id,
		).not.toBe(RETRY_TURN);
		expect(inAnswer([CAP], FROM, [], [])[0].actions).toEqual([
			{ id: RETRY_TURN, label: "Retry turn" },
		]);
	});
});
