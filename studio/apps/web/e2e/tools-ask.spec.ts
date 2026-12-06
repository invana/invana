/**
 * A job with a tool on **Ask**: a throwaway policy reads AirRoutes in the e2e Graph, Readable, and is made the
 * Model built-in's job; on Access › the policy › Tools the person sets `find_records`, one of Invana's own
 * tools, to Ask. Asked for the Irish airports in Model, the assistant's call waits on the approval card in the
 * thread; **Approve once** runs it as saved and the answer names the airports it read. Afterwards the built-in's
 * job is put back and the policy deleted.
 */
import { type APIRequestContext, expect, test } from "@playwright/test";
import { E2E_GRAPH } from "./account";
import {
	ask,
	engineAsE2e,
	fresh,
	maybeSignInAgain,
	ok,
	panel,
	signIn,
	TRIES,
} from "./panel";

const POLICY = `e2e-ask-find-records-${Date.now()}`;

let api: APIRequestContext;
let policyId = "";
let modelAgent = "";
/** The Model built-in's job before the spec, put back after it. */
let jobBefore: string | null = null;

test.beforeAll(async () => {
	api = await engineAsE2e();
	const agents: {
		id: string;
		builtin_key: string | null;
		job: { policy_id: string } | null;
	}[] = await ok(api.get("/api/agents"));
	const model = agents.find((a) => a.builtin_key === "model");
	if (!model) throw new Error("the e2e user has no Model built-in");
	modelAgent = model.id;
	jobBefore = model.job?.policy_id ?? null;
	policyId = (
		await ok(
			api.post("/api/policies", {
				data: {
					name: POLICY,
					models: [
						{ graph: E2E_GRAPH, model: "AirRoutes", default_level: "readable" },
					],
				},
			}),
		)
	).id;
	await ok(
		api.post(`/api/policies/${policyId}/attachments`, {
			data: { agent_id: modelAgent },
		}),
	);
});

test.afterAll(async () => {
	if (jobBefore)
		await ok(
			api.post(`/api/policies/${jobBefore}/attachments`, {
				data: { agent_id: modelAgent },
			}),
		);
	else if (policyId)
		await ok(
			api.delete(`/api/policies/${policyId}/attachments`, {
				params: { agent_id: modelAgent },
			}),
		);
	if (policyId) await ok(api.delete(`/api/policies/${policyId}`));
	await api.dispose();
});

test("a tool on Ask waits on the approval card; approved once, the answer uses its result", async ({
	page,
}) => {
	test.setTimeout(10 * 60_000);
	await signIn(page);

	// The job: find_records on Ask, set with the three-way control in Access › the policy › Tools.
	await page.goto(`/access/policies/${policyId}?tab=tools`);
	const mode = page.getByRole("radiogroup", { name: "Mode for find_records" });
	await expect(mode.getByRole("radio", { name: "Allow" })).toHaveAttribute(
		"aria-checked",
		"true",
	); // Invana's own tool is Allow until the policy names it
	await mode.getByRole("radio", { name: "Ask" }).click();
	await page.getByRole("button", { name: "Save", exact: true }).click();
	await maybeSignInAgain(page);
	await expect
		.poll(async () => {
			const policy = await ok(api.get(`/api/policies/${policyId}`));
			return policy.tools;
		})
		.toEqual([{ connection_id: null, tool: "find_records", mode: "ask" }]);

	// Ask for it: the call waits on the approval card in the thread.
	await page.goto(`/g/${E2E_GRAPH}/model`);
	const thread = panel(page);
	const card = thread.getByRole("region", { name: "Approval: find_records" });
	for (let i = 0; i < TRIES && !(await card.isVisible()); i++) {
		await fresh(page);
		await ask(
			page,
			"Which airports in the AirRoutes model have country equal to IE? Call find_records with model AirRoutes, type airport, where country = IE, and list their codes.",
		);
	}
	await expect(card).toBeVisible();
	await expect(
		card.getByText("Waiting for you", { exact: true }),
	).toBeVisible();
	await expect(card).toContainText("IE");
	// The composer is held: it says why, Send is gone and Stop stays.
	await expect(
		page.getByRole("status").filter({ hasText: "Waiting for your approval" }),
	).toBeVisible();
	await expect(
		page.getByRole("button", { name: "Send", exact: true }),
	).toHaveCount(0);
	await expect(
		page.getByRole("button", { name: "Stop", exact: true }),
	).toBeVisible();

	// Approve once: the call runs as saved, and the answer uses what it read.
	await card.getByRole("button", { name: "Approve once" }).click();
	await expect(thread.getByText(/\bDUB\b|Dublin/).first()).toBeVisible({
		timeout: 180_000,
	});
	await expect(card.getByText("Approved", { exact: true })).toBeVisible();

	const requests: { tool: string; state: string; scope: string | null }[] =
		await ok(api.get("/api/assistant/requests"));
	expect(requests[0]).toMatchObject({
		tool: "find_records",
		state: "approved",
		scope: "once",
	});
});
