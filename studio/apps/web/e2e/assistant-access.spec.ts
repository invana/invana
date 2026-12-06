/**
 * The Access built-in, on Access, with no Graph: asked who can read a field, it names the policies that set it;
 * asked for a change, it proposes one; accepted, the policy changed. The field is `AirRoutes.airport.city` in the
 * e2e Graph, which a throwaway policy holds at Masked; the policy is deleted afterwards.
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

const POLICY = `e2e-city-readers-${Date.now()}`;
const FIELD = "AirRoutes.airport.city";

let api: APIRequestContext;
let policyId = "";

test.beforeAll(async () => {
	api = await engineAsE2e();
	policyId = (
		await ok(
			api.post("/api/policies", {
				data: {
					name: POLICY,
					models: [
						{
							graph: E2E_GRAPH,
							model: "AirRoutes",
							default_level: "metadata_only",
						},
					],
					fields: [{ graph: E2E_GRAPH, target: FIELD, level: "masked" }],
				},
			}),
		)
	).id;
});

test.afterAll(async () => {
	if (policyId) await ok(api.delete(`/api/policies/${policyId}`));
	await api.dispose();
});

test("on Access, the Access assistant names who can read a field, proposes a change, and accepting it changes the policy", async ({
	page,
}) => {
	test.setTimeout(10 * 60_000);
	await signIn(page);
	await page.goto("/access/check");
	const thread = panel(page);

	// Who can read it: the answer names the policy that holds it.
	const named = thread.getByText(POLICY).first();
	await fresh(page);
	// The page picks the built-in: the header names Access, linking to its agent page.
	await expect(
		thread.getByRole("link", { name: "Access", exact: true }),
	).toBeVisible();
	for (let i = 0; i < TRIES && !(await named.isVisible()); i++) {
		if (i > 0) await fresh(page);
		await ask(
			page,
			`Who can read ${FIELD} in the Graph ${E2E_GRAPH}? Call list_policies, then name every policy that sets a level on that field, with its level.`,
		);
	}
	await expect(named).toBeVisible();

	// A change proposed, then accepted.
	const accept = page.getByRole("button", { name: `Accept ${POLICY}` });
	for (let i = 0; i < TRIES && !(await accept.isVisible()); i++) {
		if (i > 0) await fresh(page);
		await ask(
			page,
			`Propose changing the policy ${POLICY} so ${FIELD} in ${E2E_GRAPH} is readable. Call propose with one step: kind policy.change, policy "${POLICY}", args {"fields": [{"graph": "${E2E_GRAPH}", "target": "${FIELD}", "level": "readable"}]}.`,
		);
	}
	await accept.click();
	await maybeSignInAgain(page);
	await expect(thread.getByText("accepted", { exact: true })).toBeVisible();

	// The policy changed.
	await expect
		.poll(async () => {
			const policy = await ok(api.get(`/api/policies/${policyId}`));
			return policy.fields.find((f: { target: string }) => f.target === FIELD)
				?.level;
		})
		.toBe("readable");
});
