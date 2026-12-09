/**
 * The World editor on the shared airways Graph: a person makes a World from the models
 * they tick, gives it a box, a condition and a neighbourhood, and edits it to see the box kept. The World is removed afterwards.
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
const WORLD = `e2e-world-${Date.now()}`;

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
	await api.delete(`/api/graphs/${E2E_GRAPH}/worlds/${WORLD}`);
	await api.dispose();
});

test("a person makes a World from a model, a box, a condition and a neighbourhood, and edits it", async ({
	page,
}) => {
	test.setTimeout(90_000);
	await signIn(page, E2E_USER);
	await page.goto(`/g/${E2E_GRAPH}/model/worlds/default`);
	await page.getByRole("button", { name: "New World" }).click();

	const dialog = page.getByRole("dialog");
	await expect(dialog.getByText(`New World in ${E2E_GRAPH}`)).toBeVisible();
	await dialog.getByLabel("Name").fill(WORLD);
	await dialog.getByLabel("Description").fill("Made by the World spec");
	await dialog.getByLabel("AirRoutes", { exact: true }).check();

	// Time and place: a box.
	await dialog.getByRole("tab", { name: "Time and place" }).click();
	await dialog.getByLabel("South", { exact: true }).fill("10");
	await dialog.getByLabel("West", { exact: true }).fill("20");
	await dialog.getByLabel("North", { exact: true }).fill("30");
	await dialog.getByLabel("East", { exact: true }).fill("40");

	// Conditions: one on airport, and the engine counts what is left.
	await dialog.getByRole("tab", { name: "Conditions" }).click();
	await dialog
		.getByRole("button", { name: "Add conditions on a type" })
		.click();
	await page.getByRole("menuitem", { name: /AirRoutes · airport/ }).click();
	await dialog.getByLabel("condition 1 value").fill("e2e");
	await expect(
		dialog.getByRole("region", { name: "Conditions on AirRoutes · airport" }),
	).toContainText(/\d[\d,]* of [\d,]+/);

	// Neighbourhood: grow from a node, and the engine counts the members.
	await dialog.getByRole("tab", { name: "Neighbourhood" }).click();
	await dialog.getByRole("switch", { name: "Grow from a node" }).click();
	await expect(dialog.getByRole("region", { name: "Members" })).toContainText(
		/\d+ seeds?|\d+ members?|More than/,
	);
	await dialog.getByRole("switch", { name: "Grow from a node" }).click();

	await dialog.getByRole("button", { name: "Create World" }).click();
	await expect(page).toHaveURL(new RegExp(`/model/worlds/${WORLD}$`));

	// The World page lists what it filters on, the condition included.
	await expect(
		page.getByRole("region", { name: "What it shows and hides" }),
	).toContainText("south 10");
	await expect(
		page.getByRole("region", { name: "Filtered on" }).getByRole("row", {
			name: /airport.*all\(/,
		}),
	).toBeVisible();

	// Editing it shows what was kept, and a change saves.
	await page.getByRole("button", { name: "Edit World" }).click();
	const edit = page.getByRole("dialog");
	await expect(edit.getByText(`Edit World · ${WORLD}`)).toBeVisible();
	await expect(edit.getByLabel("Name")).toHaveValue(WORLD);
	await edit.getByRole("tab", { name: "Time and place" }).click();
	await expect(edit.getByLabel("South", { exact: true })).toHaveValue("10");
	await expect(edit.getByLabel("East", { exact: true })).toHaveValue("40");
	await edit.getByRole("tab", { name: "Models and types" }).click();
	await edit.getByLabel("Description").fill("Edited by the World spec");
	await edit.getByRole("button", { name: "Save World" }).click();
	await expect(page.getByRole("dialog")).toHaveCount(0);
	await expect(page.getByText("Edited by the World spec")).toBeVisible();
});
