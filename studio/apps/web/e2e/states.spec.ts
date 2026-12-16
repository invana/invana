/**
 * The header, the states and the page titles every page shares: Invana links to
 * Home, the product dropdown shows on every page, Setup sits before the
 * Assistant and Full screen is last; a missing Graph or World says "isn't here"
 * with a link back; Home never shows first-run while it loads; every page has one
 * h1 and no tree has an "All" row. Reads only; nothing is created.
 */
import { expect, type Page, test } from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
}

const product = (page: Page) =>
	page.getByRole("button", { name: "Products", exact: true });

test("Invana links to Home; ☰ lists Home, Agents and Access, then the Graph's Explore and Model", async ({
	page,
}) => {
	await signIn(page);
	await page.goto("/");
	await expect(product(page)).toBeVisible();
	await expect(
		page.getByRole("button", { name: "Graph", exact: true }),
	).toContainText("Choose a Graph");
	await product(page).click();
	await expect(
		page.getByRole("menuitemcheckbox", { name: /^Home/ }),
	).toBeChecked();
	await expect(
		page.getByRole("menuitemcheckbox", { name: /^Explore/ }),
	).toHaveCount(0);
	await expect(
		page.getByText("Explore and Model open inside a Graph"),
	).toBeVisible();
	await page.getByRole("menuitemcheckbox", { name: /^Access/ }).click();
	await expect(page).toHaveURL(/\/access/);

	await page.goto(`/g/${E2E_GRAPH}/explore`);
	await product(page).click();
	await expect(page.getByText(`In ${E2E_GRAPH}`)).toBeVisible();
	await expect(page.getByRole("menuitemcheckbox")).toHaveText([
		/^Home/,
		/^Agents/,
		/^Access/,
		/^Explore/,
		/^Model/,
	]);
	await page.keyboard.press("Escape");
	await page.getByRole("link", { name: "Invana, Home" }).click();
	await expect(page).toHaveURL(/\/$/);
	await expect(product(page)).toBeVisible();
});

test("Setup sits left of the Assistant and Full screen is last", async ({
	page,
}) => {
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	const header = page.getByRole("navigation").first();
	await expect(header.getByRole("button").last()).toHaveAccessibleName(
		/full screen/i,
	);
	const setup = header.getByRole("button", { name: "Setup", exact: true });
	if (await setup.count()) {
		await expect(setup).toContainText(/\d\/4/);
		const a = await setup.boundingBox();
		const b = await header
			.getByRole("button", { name: /assistant/i })
			.first()
			.boundingBox();
		expect(a && b && a.x < b.x).toBe(true);
	} else {
		// 4 of 4: the chip is gone
		await expect(header.getByText(/Setup \d\/4/)).toHaveCount(0);
	}
});

test("a missing Graph says it isn't here and links back", async ({ page }) => {
	await signIn(page);
	await page.goto("/g/no-such-graph-e2e/explore");
	await expect(page.getByText("Graph isn't here.")).toBeVisible();
	await page.getByRole("link", { name: "Back to Home" }).click();
	await expect(page).toHaveURL(/\/$/);
});

test("a bad ?world= says World isn't here and keeps the URL", async ({
	page,
}) => {
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore?world=no-such-world-e2e`);
	await expect(page.getByText("World isn't here.")).toBeVisible();
	await expect(page).toHaveURL(/world=no-such-world-e2e/);
	await expect(
		page.getByRole("link", { name: "Back to Explore" }),
	).toBeVisible();
});

test("Home shows loading, never first-run, while its reads are in flight", async ({
	page,
}) => {
	await signIn(page);
	await page.route("**/api/graphs**", async (route) => {
		await new Promise((r) => setTimeout(r, 1500));
		await route.continue();
	});
	await page.goto("/");
	await expect(page.getByText("Loading…").first()).toBeVisible();
	await expect(page.getByText(/Get started/)).toHaveCount(0);
	await expect(page.getByText("Loading…").first()).toBeHidden();
});

test("every page has one h1, and no tree has an All row", async ({ page }) => {
	await signIn(page);
	const pages = [
		"/",
		`/g/${E2E_GRAPH}/explore`,
		`/g/${E2E_GRAPH}/model`,
		`/g/${E2E_GRAPH}/model/loads`,
	];
	for (const path of pages) {
		await page.goto(path);
		await expect(page.getByRole("heading", { level: 1 }).first()).toBeVisible();
		await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
	}
	await page.goto(`/g/${E2E_GRAPH}/model`);
	await expect(page.getByRole("button", { name: /^All\b/ })).toHaveCount(0);
	await expect(page.getByRole("link", { name: /^All\b/ })).toHaveCount(0);
});

test("the Loads lead names its Graph", async ({ page }) => {
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/model/loads`);
	await expect(page.getByRole("heading", { level: 1 })).toHaveText("Loads");
	await expect(
		page.getByText(new RegExp(`\\d+ loads? in ${E2E_GRAPH}`)),
	).toBeVisible();
});
