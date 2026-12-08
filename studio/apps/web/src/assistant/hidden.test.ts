import { describe, expect, it } from "vitest";
import { banner, fixOf, HIDDEN_LLM, inAnswer } from "./hidden";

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
		expect(fixOf(alert.actions?.[0].id ?? "")).toEqual({
			policy: "p1",
			model: "Landscape",
		});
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
});
