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

	it("sends Switch it on and Attach a cap with what they act on, and offers neither without it", () => {
		const off = problemAlert({
			code: "access.tool_denied",
			detail: "Profile the data is off on airways-db.",
			side: "settings",
			connection_id: "c1",
			tab: "llms",
			switch: "qwen/qwen3:8b",
		});
		expect(off.actions).toEqual([
			{ id: "switch-on:c1/llms/qwen/qwen3:8b", label: "Switch it on" },
		]);
		expect(
			problemAlert({
				code: "access.tool_denied",
				detail: "x",
				side: "job",
				policy_id: "p1",
			}).actions,
		).toEqual([{ id: "open-policy", label: "Open policy" }]);
		const permission = problemAlert({
			code: "permission_denied",
			detail: "Profile the data is off on 'airways-db'.",
			connection_id: "c1",
			tab: "tools",
			switch: "profile_data",
		});
		expect(permission.actions).toEqual([
			{ id: "switch-on:c1/tools/profile_data", label: "Switch it on" },
		]);
		expect(
			problemAlert({ code: "permission_denied", detail: "x" }).actions,
		).toEqual([]);
		const cap = problemAlert({
			code: "access.no_cap",
			detail: "Nothing is sent to ollama: it has no cap.",
			connection_id: "c1",
		});
		expect(cap.actions?.map((a) => a.id)).toEqual([
			"attach-cap:c1",
			"open-connection",
		]);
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

	it("offers Retry on an answer that stopped arriving, with its reference", () => {
		const alert = problemAlert({
			code: "assistant.stopped",
			detail: "The answer stopped arriving. The engine is running.",
			request_id: "01a2",
		});

		expect(alert.actions?.map((a) => a.id)).toEqual(["retry"]);
		expect(alert.code).toBe("assistant.stopped · reference 01a2");
	});
});
