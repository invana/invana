/**
 * Home and its redirects: `/model` lands on the first-login Home for a user with
 * no place, a bare `/g/:graph` opens the user's last place, and the `e2e` analyst
 * sees no admin start rows and New Graph disabled. The only write is the admin's place.
 */
import { expect, type Page, test } from "@playwright/test";
import { E2E_ADMIN, E2E_FRESH, E2E_USER } from "./account";
import { ensureFreshUser, signIn } from "./users";

const GRAPH = process.env.E2E_GRAPH ?? "airways";

test.beforeAll(ensureFreshUser);

const row = (page: Page, label: string) =>
	page.getByRole("button", { name: new RegExp(`^${label}`) });

test("/model lands on Home", async ({ page }) => {
	await signIn(page, E2E_FRESH);
	await page.goto("/model");
	await expect(page).toHaveURL(/\/$/);
	await expect(page.getByRole("heading", { name: /^Welcome, / })).toBeVisible();
	await expect(row(page, "Connect a database")).toBeVisible();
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

test("an analyst sees no admin start rows and New Graph disabled", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto("/");
	await expect(row(page, "Open a Graph")).toBeVisible();
	await expect(row(page, "Connect a database")).toHaveCount(0);
	await expect(row(page, "New Graph")).toBeDisabled();
	await expect(row(page, "Import a model")).toHaveCount(0);
});
