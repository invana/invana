/**
 * Home and its redirects: `/model` lands on the first-login Home for a user with
 * no place, a bare `/g/:graph` opens the user's last place, and the `e2e` analyst
 * sees New Graph disabled and no start rows. The only write is the admin's place.
 */
import { expect, type Page, test } from "@playwright/test";
import { E2E_ADMIN, E2E_FRESH, E2E_USER } from "./account";
import { ensureFreshUser, signIn } from "./users";

const GRAPH = process.env.E2E_GRAPH ?? "airways";

test.beforeAll(ensureFreshUser);

const yourGraphs = (page: Page) =>
	page
		.locator("section")
		.filter({ has: page.getByRole("heading", { name: "Your Graphs" }) });

test("/model lands on Home", async ({ page }) => {
	await signIn(page, E2E_FRESH);
	await page.goto("/model");
	await expect(page).toHaveURL(/\/$/);
	await expect(page.getByRole("heading", { name: /^Welcome, / })).toBeVisible();
	await expect(page.getByText(/^Get started/)).toBeVisible();
	await expect(
		yourGraphs(page).getByText(/You haven.t opened a Graph yet/),
	).toBeVisible();
});

test("a bare Graph address opens it in Explore", async ({ page }) => {
	await signIn(page, E2E_ADMIN);
	// Make the place itself: the Studio puts it 2 s after the page opens.
	const put = page.waitForResponse(
		(r) =>
			r.request().method() === "PUT" &&
			r.url().endsWith(`/api/graphs/${GRAPH}/place`),
		{ timeout: 10_000 },
	);
	await page.goto(`/g/${GRAPH}/explore`);
	expect((await put).status()).toBe(204);
	await page.goto(`/g/${GRAPH}`);
	await expect(page).toHaveURL(new RegExp(`/g/${GRAPH}/explore$`));
});

test("an analyst sees New Graph disabled, the two tabs and no start rows", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto("/");
	const graphs = yourGraphs(page);
	await expect(
		graphs.getByRole("button", { name: "New Graph" }),
	).toBeDisabled();
	await expect(graphs.getByRole("tab", { name: "Recent" })).toBeVisible();
	await expect(graphs.getByRole("tab", { name: "All" })).toBeVisible();
	await expect(page.getByText("Open a Graph")).toHaveCount(0);
	await expect(page.getByText("Import a model")).toHaveCount(0);
});
