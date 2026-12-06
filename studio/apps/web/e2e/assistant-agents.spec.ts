/**
 * The Agents built-in, on Agents, with no Graph: asked to make an agent that summarises runs, it proposes one;
 * accepted, the agent is listed. The agent is deleted afterwards.
 */
import { type APIRequestContext, expect, test } from "@playwright/test";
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

const AGENT = `e2e-run-summariser-${Date.now()}`;

let api: APIRequestContext;

test.beforeAll(async () => {
	api = await engineAsE2e();
});

test.afterAll(async () => {
	const agents: { id: string; name: string }[] = await ok(
		api.get("/api/agents"),
	);
	const made = agents.find((a) => a.name === AGENT);
	if (made) await ok(api.delete(`/api/agents/${made.id}`));
	await api.dispose();
});

test("on Agents, the Agents assistant proposes an agent that summarises runs, and accepting it lists the agent", async ({
	page,
}) => {
	test.setTimeout(8 * 60_000);
	await signIn(page);
	await page.goto("/agents");
	const thread = panel(page);
	await fresh(page);
	// The page picks the built-in: the header names Agents, linking to its agent page.
	await expect(
		thread.getByRole("link", { name: "Agents", exact: true }),
	).toBeVisible();

	const accept = page.getByRole("button", { name: `Accept ${AGENT}` });
	for (let i = 0; i < TRIES && !(await accept.isVisible()); i++) {
		if (i > 0) await fresh(page);
		await ask(
			page,
			`Make me an agent named ${AGENT} that summarises my agents' runs. Call propose with one step: kind agent.create, args {"name": "${AGENT}", "instructions": "Summarise the runs you are given: what ran, what was refused, and why."}.`,
		);
	}
	await accept.click();
	await maybeSignInAgain(page);
	await expect(thread.getByText("accepted", { exact: true })).toBeVisible();

	// The agent is listed on Agents, among the person's own.
	await expect(
		page.getByRole("row").filter({ hasText: AGENT }).getByRole("link", {
			name: AGENT,
		}),
	).toBeVisible();
});
