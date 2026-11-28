/**
 * The guardrail dialog on the shared airways Graph: a person adds a masked guardrail on a real
 * property, sees what the target matches before saving, and finds it in the table. It is removed
 * afterwards.
 */
import {
	type APIRequestContext,
	expect,
	request,
	test,
} from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";
import { signIn } from "./users";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const NAME = `e2e rail ${Date.now()}`;
const TARGET = "AirRoutes.airport.code";

let api: APIRequestContext;

test.beforeAll(async () => {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await anon.post("/api/auth/login", {
		data: { username: E2E_USER, password: E2E_PASSWORD },
	});
	expect(login.ok()).toBe(true);
	const { access_token } = await login.json();
	await anon.dispose();
	api = await request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${access_token}` },
	});
});

test.afterAll(async () => {
	const made = await api.get(`/api/graphs/${E2E_GRAPH}/guardrails`);
	if (made.ok()) {
		const rails = (await made.json()) as { id: string; name: string }[];
		for (const rail of rails.filter((r) => r.name === NAME))
			await api.delete(`/api/graphs/${E2E_GRAPH}/guardrails/${rail.id}`);
	}
	await api.dispose();
});

test("a person adds a masked guardrail after seeing what its target matches", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto(`/g/${E2E_GRAPH}/model/guardrails`);
	await page
		.getByRole("button", { name: /New guardrail/ })
		.first()
		.click();

	const dialog = page.getByRole("dialog");
	await dialog.getByLabel("Name").fill(NAME);
	await dialog.getByRole("radio", { name: /^Masked/ }).check();
	await dialog.getByLabel("Target").fill(TARGET);
	await expect(
		dialog.getByRole("status", { name: "What it matches" }),
	).toContainText("Matches 1 property");
	await dialog.getByRole("button", { name: "Add guardrail" }).click();

	await expect(page.getByRole("dialog")).toHaveCount(0);
	await expect(page.getByRole("row", { name: new RegExp(NAME) })).toBeVisible();
});
