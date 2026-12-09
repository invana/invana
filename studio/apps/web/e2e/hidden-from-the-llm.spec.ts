/**
 * Hidden from the LLM: a model a policy keeps from the assistant's LLM is loud before the first question (an alert
 * above the composer, a `1 blocked` badge), and nothing else is.
 *
 * | Test | Hidden by | Shows |
 * |---|---|---|
 * | the job | the agent's job | the alert naming the job; **Fix** shows Invana's step in the banner: **Reject** keeps the job, **Accept** adds the model |
 * | the cap | the LLM's cap | the alert naming the cap and an LLM that would reach it, **Change the LLM**; with a cap that covers nothing, one alert for every model |
 *
 * Explore, whose job and cap cover every model, shows neither. The spec makes its own policies, agents and a second
 * connection to the same LLM, never touching another spec's, deletes them afterwards, and saves only its own job policy, which afterAll deletes.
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
const AGENT = `e2e-hidden-${STAMP}`;
const JOB = `e2e AirRoutes only ${STAMP}`;
const CAPPED = `e2e-capped-${STAMP}`;
const BOTH = `e2e both models ${STAMP}`;
const CAP = `e2e cap AirRoutes only ${STAMP}`;
const NOTHING = `e2e cap nothing ${STAMP}`;
const LLM_TWIN = `e2e-llm-twin-${STAMP}`;

let api: APIRequestContext;
let llm: string;
const made = {
	agents: [] as string[],
	policies: [] as string[],
	connection: "",
};
let jobId: string;
let twinId: string;

async function policy(name: string, models: string[]): Promise<string> {
	const models_ = models.map((model) => ({
		graph: E2E_GRAPH,
		model,
		default_level: "readable",
	}));
	const p = await ok(
		api.post("/api/policies", { data: { name, models: models_ } }),
	);
	made.policies.push(p.id);
	return p.id;
}

async function agent(
	name: string,
	connection: string,
	job: string,
): Promise<void> {
	const a = await ok(
		api.post("/api/agents", { data: { name, connection_id: connection, llm } }),
	);
	made.agents.push(a.id);
	await ok(
		api.post(`/api/policies/${job}/attachments`, { data: { agent_id: a.id } }),
	);
}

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
	llm = agents.find((a) => a.builtin_key === "explore")?.llm ?? "";

	// The job: an agent on the e2e LLM whose job covers AirRoutes alone.
	jobId = await policy(JOB, ["AirRoutes"]);
	await agent(AGENT, base.id, jobId);

	// The cap: a second connection to the same LLM, capped to AirRoutes, and an agent on it whose job covers both.
	const twin = await ok(
		api.post("/api/connections", {
			data: { name: LLM_TWIN, kind: base.kind, config: base.config },
		}),
	);
	twinId = made.connection = twin.id;
	await ok(
		api.patch(`/api/connections/${twinId}/llms`, {
			data: { llms: { [llm]: { in_use: true } } },
		}),
	);
	const cap = await policy(CAP, ["AirRoutes"]);
	await ok(
		api.post(`/api/policies/${cap}/attachments`, {
			data: { connection_id: twinId },
		}),
	);
	await agent(CAPPED, twinId, await policy(BOTH, ["AirRoutes", "Continents"]));
});

test.afterAll(async () => {
	for (const id of made.agents) await ok(api.delete(`/api/agents/${id}`));
	if (made.connection)
		await ok(api.delete(`/api/connections/${made.connection}`));
	for (const id of made.policies) await ok(api.delete(`/api/policies/${id}`));
	await api.dispose();
});

test("an agent whose job leaves out a model warns before the first question, and Fix writes Invana's step in the banner: Reject keeps the job, Accept adds the model", async ({
	page,
}) => {
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	await fresh(page);

	// Explore's job and cap cover both models: nothing is blocked.
	await expect(
		page.getByRole("textbox", { name: "Ask the assistant" }),
	).toBeVisible();
	await expect(page.getByText(/can't reach/)).toHaveCount(0);
	await expect(page.getByText(/\d+ blocked/)).toHaveCount(0);

	// A new conversation with the agent: Continents is hidden by its job, said before anything is asked.
	await page.getByRole("button", { name: "Agent", exact: true }).click();
	await page.getByRole("option", { name: new RegExp(`^${AGENT}`) }).click();
	const alert = page
		.getByRole("alert")
		.filter({ hasText: `${AGENT} can't reach Continents.` });
	await expect(alert).toBeVisible();
	await expect(alert).toContainText(`Its job, ${JOB}, does not include it.`);
	await expect(alert).toContainText("access.hidden · job");
	await expect(page.getByText("1 blocked", { exact: true })).toBeVisible();

	// Fix writes Invana's step in the banner; nothing is saved until Accept.
	const fix = alert.getByRole("button", {
		name: "Fix: add Continents to its job",
	});
	await fix.click();
	const step = page
		.getByRole("alert")
		.filter({ hasText: `Add Continents to ${JOB} at Metadata only?` });
	await expect(step).toBeVisible();
	await expect(step).toContainText(
		`Written by Invana from this refusal. Accepting saves ${JOB} after you sign in again.`,
	);
	await expect(step).toContainText("policy.change · invana");
	await expect(step.getByRole("button", { name: "Accept" })).toBeVisible();
	await expect(step.getByRole("button", { name: "Reject" })).toBeVisible();
	const before: { models: { model: string }[] } = await ok(
		api.get(`/api/policies/${jobId}`),
	);
	expect(before.models.map((m) => m.model)).toEqual(["AirRoutes"]);

	// Reject: the problem is back, with Fix.
	await step.getByRole("button", { name: "Reject" }).click();
	await expect(alert).toBeVisible();
	await expect(fix).toBeVisible();

	// Fix again, then Accept: the engine saves the job as the person.
	await fix.click();
	await expect(step).toBeVisible();
	await step.getByRole("button", { name: "Accept" }).click();
	await maybeSignInAgain(page);
	await expect(alert).toHaveCount(0);
	await expect(page.getByText("1 blocked", { exact: true })).toHaveCount(0);
	await expect
		.poll(async () => {
			const job: { models: { model: string }[] } = await ok(
				api.get(`/api/policies/${jobId}`),
			);
			return job.models.map((m) => m.model).sort();
		})
		.toEqual(["AirRoutes", "Continents"]);
});

test("a cap that leaves out a model names an LLM that would reach it, and one that covers nothing says every model", async ({
	page,
}) => {
	await signIn(page);

	// Continents is hidden by the cap, and the e2e LLM's own cap covers it: Change the LLM is offered.
	await talkTo(page, CAPPED);
	const alert = page
		.getByRole("alert")
		.filter({ hasText: `${llm} can't reach Continents.` });
	await expect(alert).toBeVisible();
	await expect(alert).toContainText(
		`${CAP}, the cap on ${LLM_TWIN}, does not include it.`,
	);
	await expect(alert).toContainText(/can reach it\./);
	await expect(alert).toContainText("access.hidden · cap");
	await expect(
		alert.getByRole("button", { name: "Fix: add Continents at Metadata only" }),
	).toBeVisible();
	await expect(
		alert.getByRole("button", { name: "Open policy" }),
	).toBeVisible();
	await expect(page.getByText("1 blocked", { exact: true })).toBeVisible();

	// Change the LLM opens the agent's LLM tab, where it is changed.
	await alert.getByRole("button", { name: "Change the LLM" }).click();
	await expect(page).toHaveURL(/\/agents\/[^/?]+\?tab=llm/);

	// A cap that covers nothing: one alert for the whole Graph, with no Fix.
	const nothing = await policy(NOTHING, []);
	await ok(
		api.post(`/api/policies/${nothing}/attachments`, {
			data: { connection_id: twinId },
		}),
	);
	await talkTo(page, CAPPED);
	const every = page
		.getByRole("alert")
		.filter({ hasText: `${llm} can't reach any model in ${E2E_GRAPH}.` });
	await expect(every).toBeVisible();
	await expect(every).toContainText(
		`${NOTHING}, the cap on ${LLM_TWIN}, includes none of them.`,
	);
	await expect(
		page.getByRole("alert").filter({ hasText: /can't reach/ }),
	).toHaveCount(1);
	await expect(every.getByRole("button", { name: /^Fix/ })).toHaveCount(0);
	await expect(
		every.getByRole("button", { name: "Change the LLM" }),
	).toBeVisible();
});
