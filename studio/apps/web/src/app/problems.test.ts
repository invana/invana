import { describe, expect, it } from "vitest";
import { isKnown, problemAlert } from "./problems";

describe("a problem as Studio shows it", () => {
	it("keeps the engine's words and adds the code's tone and fix", () => {
		const alert = problemAlert({
			code: "assistant.no_llm",
			detail: "No LLM is picked and there is no assistant default.",
		});
		expect(alert).toEqual({
			tone: "error",
			title: "No LLM is picked and there is no assistant default.",
			actions: [{ id: "pick-llm", label: "Pick an LLM" }],
			code: "assistant.no_llm",
		});
		expect(
			problemAlert({ code: "access.tool_denied", detail: "x", side: "job" })
				.code,
		).toBe("access.tool_denied · job");
	});

	it("offers Open policy only when the engine names the policy", () => {
		const named = problemAlert({
			code: "access.path",
			detail: "cases/2026/brief.md is beyond Model's job.",
			side: "job",
			policy_id: "p1",
		});
		expect(named.actions).toEqual([
			{ id: "open-policy", label: "Open policy" },
		]);
		const unnamed = problemAlert({ code: "access.path", detail: "x" });
		expect(unnamed.actions).toEqual([]);
	});

	it("shows a code the spec does not name as the generic error, with its reference", () => {
		expect(isKnown("internal_error")).toBe(false);
		expect(
			problemAlert({ code: "internal_error", detail: "", request_id: "r1" }),
		).toEqual({
			tone: "error",
			title: "Something went wrong.",
			code: "reference r1",
		});
	});
});
