/**
 * ⌘K search on the dev Graph (`E2E_GRAPH`): Jump back in returns to the page you
 * were on, a model's name opens its page, and `b:` picks the Boards filter that
 * Backspace removes. Reads only; the places it puts are the user's own.
 */
import { expect, type Page, request, test } from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";
import { signIn } from "./users";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";

async function firstModel() {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await anon.post("/api/auth/login", {
		data: { username: E2E_USER, password: E2E_PASSWORD },
	});
	const { access_token } = await login.json();
	const models = await anon.get(`/api/graphs/${E2E_GRAPH}/global-model`, {
		headers: { authorization: `Bearer ${access_token}` },
	});
	const first = (await models.json()).models[0]?.name as string;
	await anon.dispose();
	return first;
}

/** Opens ``path`` and waits for Studio's put of that place to land. */
async function visit(page: Page, path: string) {
	const put = page.waitForResponse(
		(r) =>
			r.request().method() === "PUT" &&
			r.url().includes(`/api/graphs/${E2E_GRAPH}/place`),
	);
	await page.goto(path);
	await put;
}

test("⌘K returns to the page you were on and opens a model by name", async ({
	page,
}) => {
	const first = await firstModel();
	await signIn(page, E2E_USER);
	await visit(page, `/g/${E2E_GRAPH}/model/guardrails`);
	await visit(page, `/g/${E2E_GRAPH}/model`);

	await page.keyboard.press("ControlOrMeta+k");
	const dialog = page.getByRole("dialog", { name: "Search" });
	await expect(dialog).toBeVisible();
	const card = dialog.getByRole("option", { name: /Guardrails/ }).first();
	await expect(card).toBeVisible();
	const preview = dialog.locator("aside");
	await expect(
		preview.getByRole("term").filter({ hasText: /^Guardrails$/ }),
	).toBeVisible();
	await page.keyboard.press("Enter");
	await expect(page).toHaveURL(new RegExp(`/g/${E2E_GRAPH}/model/guardrails`));

	await page.keyboard.press("ControlOrMeta+k");
	await dialog.getByPlaceholder("Search Invana or jump to…").fill(first);
	const result = dialog
		.getByRole("option", { name: new RegExp(`^${first}`) })
		.first();
	await result.hover();
	await expect(
		preview.getByRole("term").filter({ hasText: /^Active version$/ }),
	).toBeVisible();
	await expect(
		preview.getByRole("term").filter({ hasText: /^Node types$/ }),
	).toBeVisible();
	await result.click();
	await expect(page).toHaveURL(new RegExp(`/models/${first}`));
});

test("b: picks the Boards filter and Backspace removes it", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto(`/g/${E2E_GRAPH}/model`);
	await page.getByRole("button", { name: /Search or jump to/ }).waitFor();

	await page.keyboard.press("ControlOrMeta+k");
	const dialog = page.getByRole("dialog", { name: "Search" });
	const input = dialog.getByPlaceholder("Search Invana or jump to…");
	await input.fill("b:");
	await expect(dialog.getByRole("tab", { name: /^Boards/ })).toHaveAttribute(
		"aria-selected",
		"true",
	);
	await expect(
		dialog.getByRole("button", { name: "Remove the Boards filter" }),
	).toBeVisible();

	await page.keyboard.press("Backspace");
	await expect(
		dialog.getByRole("button", { name: "Remove the Boards filter" }),
	).toHaveCount(0);
	await expect(dialog.getByRole("tab", { name: /^All/ })).toHaveAttribute(
		"aria-selected",
		"true",
	);
});
