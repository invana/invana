/**
 * What would refuse a question is loud before it is asked: an alert above the composer with its fix, and a `1 blocked`
 * badge, and nothing else is.
 *
 * | Test | Missing | Shows |
 * |---|---|---|
 * | no job | the agent's job | `<agent> has no job`; **Attach a job** opens the agent's Access tab |
 * | no cap | the LLM's cap | `Nothing is sent to <connection>`; **Attach a cap** opens Settings › Connections |
 * | no LLM | the agent's LLM, switched off | `... is not in use on <connection>`; **Pick an LLM** opens Settings › Connections |
 * | its page | the agent's job | the agent's page says it has no job and is not run; **Attach a job** opens its Access tab |
 *
 * The spec makes its own agents, a policy and a second connection to the same LLM, deletes them afterwards and
 * saves nothing. Explore, which has a job and a cap, shows neither.
 */
import {
	type APIRequestContext,
	expect,
	type Page,
	test,
} from "@playwright/test";
import { E2E_GRAPH } from "./account";
import { E2E_LLM_CONNECTION } from "./airways";
import { engineAsE2e, fresh, ok, signIn } from "./panel";

const STAMP = Date.now();
const NO_JOB = `e2e-no-job-${STAMP}`;
const NO_CAP = `e2e-no-cap-${STAMP}`;
const JOB = `e2e job ${STAMP}`;
const TWIN = `e2e-uncapped-${STAMP}`;

let api: APIRequestContext;
const made = { agents: [] as string[], policy: "", connection: "" };
let llmName = "";

/** Open Explore in the Graph on a new conversation, then pick `name` in the composer's Agent control. */
async function talkTo(page: Page, name: string) {
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	await fresh(page);
	await page.getByRole("button", { name: "Agent", exact: true }).click();
	await page.getByRole("option", { name: new RegExp(`^${name}`) }).click();
}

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
	const llm = agents.find((a) => a.builtin_key === "explore")?.llm ?? "";
	llmName = llm;

	// No job: an agent on the e2e LLM, whose cap is the connection's own, with nothing attached to it.
	const bare = await ok(
		api.post("/api/agents", {
			data: { name: NO_JOB, connection_id: base.id, llm },
		}),
	);
	made.agents.push(bare.id);

	// No cap: a second connection to the same LLM, never capped, and an agent on it that has a job.
	const twin = await ok(
		api.post("/api/connections", {
			data: { name: TWIN, kind: base.kind, config: base.config },
		}),
	);
	made.connection = twin.id;
	await ok(
		api.patch(`/api/connections/${twin.id}/llms`, {
			data: { llms: { [llm]: { in_use: true } } },
		}),
	);
	const job = await ok(
		api.post("/api/policies", {
			data: {
				name: JOB,
				models: [
					{ graph: E2E_GRAPH, model: "AirRoutes", default_level: "readable" },
				],
			},
		}),
	);
	made.policy = job.id;
	const uncapped = await ok(
		api.post("/api/agents", {
			data: { name: NO_CAP, connection_id: twin.id, llm },
		}),
	);
	made.agents.push(uncapped.id);
	await ok(
		api.post(`/api/policies/${job.id}/attachments`, {
			data: { agent_id: uncapped.id },
		}),
	);
});

test.afterAll(async () => {
	for (const id of made.agents) await ok(api.delete(`/api/agents/${id}`));
	if (made.connection)
		await ok(api.delete(`/api/connections/${made.connection}`));
	if (made.policy) await ok(api.delete(`/api/policies/${made.policy}`));
	await api.dispose();
});

test("an agent with no job warns before the first question, and Attach a job opens its Access tab", async ({
	page,
}) => {
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	await fresh(page);

	// Explore has a job and a cap: nothing is blocked.
	await expect(
		page.getByRole("textbox", { name: "Ask the assistant" }),
	).toBeVisible();
	await expect(page.getByText(/has no job|has no cap/)).toHaveCount(0);
	await expect(page.getByText(/\d+ blocked/)).toHaveCount(0);

	await talkTo(page, NO_JOB);
	const alert = page
		.getByRole("alert")
		.filter({ hasText: `${NO_JOB} has no job, so it sees nothing.` });
	await expect(alert).toBeVisible();
	await expect(alert).toContainText("access.no_job");
	await expect(page.getByText("1 blocked", { exact: true })).toBeVisible();

	await alert.getByRole("button", { name: "Attach a job" }).click();
	await expect(page).toHaveURL(/\/agents\/[^/?]+\?tab=access/);
});

test("an LLM with no cap warns before the first question, and Attach a cap opens Settings › Connections", async ({
	page,
}) => {
	await signIn(page);
	await talkTo(page, NO_CAP);
	const alert = page
		.getByRole("alert")
		.filter({ hasText: `Nothing is sent to ${TWIN}: it has no cap.` });
	await expect(alert).toBeVisible();
	await expect(alert).toContainText("access.no_cap");
	await expect(page.getByText("1 blocked", { exact: true })).toBeVisible();

	await alert.getByRole("button", { name: "Attach a cap" }).click();
	await expect(page).toHaveURL(/[?&]settings=connections/);
});

test("an agent with no job says so on its page, and Attach a job opens its Access tab", async ({
	page,
}) => {
	await signIn(page);
	const agents: { id: string; name: string }[] = await ok(
		api.get("/api/agents"),
	);
	const bare = agents.find((a) => a.name === NO_JOB);
	await page.goto(`/agents/${bare?.id}`);
	const alert = page.getByRole("alert").filter({
		hasText: `${NO_JOB} has no job, so it sees nothing and is not run.`,
	});
	await expect(alert).toBeVisible();
	await expect(alert).toContainText("agent.no_job");

	await alert.getByRole("button", { name: "Attach a job" }).click();
	await expect(page).toHaveURL(/\/agents\/[^/?]+\?tab=access/);
});

test("an agent whose LLM is switched off says so before the first question, and Pick an LLM opens Settings › Connections", async ({
	page,
}) => {
	await ok(
		api.patch(`/api/connections/${made.connection}/llms`, {
			data: { llms: { [llmName]: { in_use: false } } },
		}),
	);
	await signIn(page);
	await talkTo(page, NO_CAP);
	const alert = page
		.getByRole("alert")
		.filter({ hasText: `is not in use on '${TWIN}'` });
	await expect(alert).toBeVisible();
	await expect(alert).toContainText("assistant.no_llm");
	await expect(page.getByText(/has no cap/)).toHaveCount(0);

	await alert.getByRole("button", { name: "Pick an LLM" }).click();
	await expect(page).toHaveURL(/[?&]settings=connections/);
});
