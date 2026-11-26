/**
 * The shell on the dev Graph (`E2E_GRAPH`, `airways` by default): the status
 * bar shows the engine's counts, ⌘K opens a model by name, and ⌘B folds the
 * views column. Reads only; nothing is changed.
 */
import { expect, type Page, request, test } from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD } from "./account";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const GRAPH = process.env.E2E_GRAPH ?? "airways";

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_ADMIN);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_ADMIN }).waitFor();
}

async function graphInfo() {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await anon.post("/api/auth/login", {
		data: { username: E2E_ADMIN, password: E2E_PASSWORD },
	});
	const { access_token } = await login.json();
	const info = await anon.get(`/api/graphs/${GRAPH}`, {
		headers: { authorization: `Bearer ${access_token}` },
	});
	expect(info.ok()).toBe(true);
	const body = await info.json();
	const models = await anon.get(`/api/graphs/${GRAPH}/global-model`, {
		headers: { authorization: `Bearer ${access_token}` },
	});
	const first = (await models.json()).models[0]?.name as string;
	await anon.dispose();
	return { ...body, first };
}

test("the status bar, ⌘K and ⌘B", async ({ page }) => {
	const info = await graphInfo();
	await signIn(page);
	await page.goto(`/g/${GRAPH}/model`);

	const status = page.getByLabel("Status");
	await expect(status).toContainText(`${info.name} · ${info.connection_kind}`);
	await expect(status).toContainText(
		`${info.models} model${info.models === 1 ? "" : "s"}`,
	);
	await expect(status).toContainText(`${info.edge_types} edge type`);

	await page.keyboard.press("ControlOrMeta+k");
	await page.getByPlaceholder(/Open a view/).fill(info.first);
	await page
		.getByRole("option", { name: new RegExp(`^${info.first}`) })
		.first()
		.click();
	await expect(page).toHaveURL(new RegExp(`/models/${info.first}`));

	const views = page.getByRole("navigation", { name: /views/i }).first();
	await expect(page.getByText("Global model").first()).toBeVisible();
	await page.keyboard.press("ControlOrMeta+b");
	await expect(views.getByText("Global model")).toBeHidden();
	await page.keyboard.press("ControlOrMeta+b");
});

test("the lit rail item is the current page, and the tree column's put-away state survives a reload", async ({
	page,
}) => {
	await signIn(page);
	await page.goto(`/g/${GRAPH}/model`);

	const rail = page
		.getByRole("navigation")
		.filter({ has: page.getByRole("button", { name: /^Global model/ }) })
		.first();
	const lit = rail.locator('button[aria-current="page"]');
	await expect(lit).toHaveCount(1);
	await expect(lit).toHaveAccessibleName(/^Global model/);

	const filter = page.getByPlaceholder(/Filter models and types/);
	await expect(filter).toBeVisible();

	await lit.click();
	await expect(filter).toBeHidden();
	await page.reload();
	await expect(rail.locator('button[aria-current="page"]')).toHaveCount(1);
	await expect(filter).toBeHidden();

	await rail.getByRole("button", { name: /^Global model/ }).click();
	await expect(filter).toBeVisible();
});

test("outside a Graph the status bar says so and shows no Graph or loads", async ({
	page,
}) => {
	await signIn(page);
	await page.goto("/");

	const status = page.getByLabel("Status");
	await expect(status).toHaveText(/No Graph open/);
	await expect(status).not.toContainText(GRAPH);
	await expect(status).not.toContainText(/running/i);
});
