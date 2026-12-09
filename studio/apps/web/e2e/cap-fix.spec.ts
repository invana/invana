/**
 * Attach a cap: an LLM connection with no cap is loud before the first question, and Invana writes the fix.
 *
 * | Test | Shows |
 * |---|---|
 * | attach a cap | the alert **Attach a cap**; Invana's step (**Accept** / **Reject**); Reject restores the alert; Accept attaches Metadata only as the connection's cap |
 * | switch it on | `?settings=connections/<id>/tools/<tool>` opens the Tools tab with that tool's row marked and in view |
 *
 * The spec makes its own connection (a second one to the e2e LLM, no cap) and agent, and deletes them afterwards;
 * deleting the connection detaches the cap.
 */
import {
	type APIRequestContext,
	expect,
	type Page,
	test,
} from "@playwright/test";
import { E2E_GRAPH } from "./account";
import { E2E_LLM_CONNECTION } from "./airways";
import { engineAsE2e, fresh, maybeSignInAgain, ok, signIn } from "./panel";

const STAMP = Date.now();
const AGENT = `e2e-nocap-${STAMP}`;
const NOCAP = `e2e-nocap-llm-${STAMP}`;

let api: APIRequestContext;
let connectionId = "";
let agentId = "";
let jobId = "";
let llm = "";
let starterId = "";

type Policy = {
	id: string;
	name: string;
	builtin?: boolean;
	attached?: { kind: string; connection_id?: string }[];
};

test.beforeAll(async () => {
	api = await engineAsE2e();
	const connections: {
		id: string;
		name: string;
		kind: string;
		config: Record<string, unknown>;
	}[] = await ok(api.get("/api/connections"));
	const base = connections.find((c) => c.name === E2E_LLM_CONNECTION);
	if (!base) throw new Error(`The e2e user has no ${E2E_LLM_CONNECTION}.`);
	const agents: { builtin_key: string | null; llm: string }[] = await ok(
		api.get("/api/agents"),
	);
	llm = agents.find((a) => a.builtin_key === "explore")?.llm ?? "";

	const policies: Policy[] = await ok(api.get("/api/policies"));
	const starter = policies.find((p) => p.builtin && p.name === "Metadata only");
	if (!starter) throw new Error("No built-in Metadata only policy.");
	starterId = starter.id;

	const made = await ok(
		api.post("/api/connections", {
			data: { name: NOCAP, kind: base.kind, config: base.config },
		}),
	);
	connectionId = made.id;
	await ok(
		api.patch(`/api/connections/${connectionId}/llms`, {
			data: { llms: { [llm]: { in_use: true } } },
		}),
	);
	const a = await ok(
		api.post("/api/agents", {
			data: { name: AGENT, connection_id: connectionId, llm },
		}),
	);
	agentId = a.id;
	// A job covering the Graph's models, so the missing cap is the only thing blocked.
	const job = await ok(
		api.post("/api/policies", {
			data: {
				name: `e2e cap-fix job ${STAMP}`,
				models: ["AirRoutes", "Continents"].map((model) => ({
					graph: E2E_GRAPH,
					model,
					default_level: "readable",
				})),
			},
		}),
	);
	jobId = job.id;
	await ok(
		api.post(`/api/policies/${jobId}/attachments`, {
			data: { agent_id: agentId },
		}),
	);
});

test.afterAll(async () => {
	if (agentId) await ok(api.delete(`/api/agents/${agentId}`));
	if (connectionId) await ok(api.delete(`/api/connections/${connectionId}`));
	if (jobId) await ok(api.delete(`/api/policies/${jobId}`));
	await api.dispose();
});

async function capsOn(): Promise<string[]> {
	const p: Policy = await ok(api.get(`/api/policies/${starterId}`));
	return (p.attached ?? [])
		.filter((x) => x.kind === "cap")
		.map((x) => x.connection_id ?? "");
}

async function talkTo(page: Page, name: string) {
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	await fresh(page);
	await page.getByRole("button", { name: "Agent", exact: true }).click();
	await page.getByRole("option", { name: new RegExp(`^${name}`) }).click();
}

test("a connection with no cap says so, and Attach a cap writes Invana's step: Reject keeps it open, Accept attaches Metadata only", async ({
	page,
}) => {
	await signIn(page);
	await talkTo(page, AGENT);

	const alert = page
		.getByRole("alert")
		.filter({ hasText: `Nothing is sent to ${NOCAP}: it has no cap.` });
	await expect(alert).toBeVisible();
	await expect(page.getByText("1 blocked", { exact: true })).toBeVisible();
	await expect(
		alert.getByRole("button", { name: "Open connection" }),
	).toBeVisible();

	const attach = alert.getByRole("button", { name: "Attach a cap" });
	await attach.click();
	const step = page
		.getByRole("alert")
		.filter({ hasText: `Attach Metadata only as the cap of ${NOCAP}?` });
	await expect(step).toBeVisible();
	await expect(step).toContainText(
		"Written by Invana from this refusal. Only names and kinds would be sent, never a value. A Cloud LLM asks you to sign in again to accept.",
	);
	await expect(step).toContainText("cap.attach · invana");
	await expect(step.getByRole("button", { name: "Accept" })).toBeVisible();
	await expect(step.getByRole("button", { name: "Reject" })).toBeVisible();
	expect(await capsOn()).not.toContain(connectionId);

	// Reject: the problem is back.
	await step.getByRole("button", { name: "Reject" }).click();
	await expect(alert).toBeVisible();
	await expect(attach).toBeVisible();
	expect(await capsOn()).not.toContain(connectionId);

	// Attach again, then Accept.
	await attach.click();
	await expect(step).toBeVisible();
	await step.getByRole("button", { name: "Accept" }).click();
	await maybeSignInAgain(page);
	await expect(alert).toHaveCount(0);
	await expect(step).toHaveCount(0);
	await expect(page.getByText("1 blocked", { exact: true })).toHaveCount(0);
	await expect.poll(capsOn).toContain(connectionId);
});

test("a deep link marks a connection's tool row and scrolls it into view", async ({
	page,
}) => {
	const { tools }: { tools: { name: string }[] } = await ok(
		api.get(`/api/connections/${connectionId}/tools`),
	);
	const tool = tools[0]?.name;
	if (!tool) throw new Error("The new connection lists no tools.");

	await signIn(page);
	await page.goto(
		`/g/${E2E_GRAPH}/explore?settings=connections/${connectionId}/tools/${encodeURIComponent(tool)}`,
	);
	const row = page.locator("tr.bg-accent").filter({ hasText: tool });
	await expect(row).toBeVisible();
	await expect(row).toBeInViewport();
	await expect(row).toHaveClass(/bg-accent/);
});
