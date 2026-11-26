/**
 * Home and its redirects: `/model` lands on Home, a bare `/g/:graph` opens the
 * Graph in Explore, and the `e2e` analyst sees no admin or modeller start rows.
 * Reads only; nothing is changed.
 */
import { expect, type Page, test } from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD, E2E_USER } from "./account";

const GRAPH = process.env.E2E_GRAPH ?? "airways";

async function signIn(page: Page, username: string) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(username);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: username }).waitFor();
}

const row = (page: Page, label: string) =>
	page.getByRole("button", { name: new RegExp(`^${label}`) });

test("/model lands on Home", async ({ page }) => {
	await signIn(page, E2E_ADMIN);
	await page.goto("/model");
	await expect(page).toHaveURL(/\/$/);
	await expect(page.getByRole("heading", { name: /^Welcome, / })).toBeVisible();
	await expect(row(page, "Connect a database")).toBeVisible();
});

test("a bare Graph address opens it in Explore", async ({ page }) => {
	await signIn(page, E2E_ADMIN);
	await page.goto(`/g/${GRAPH}`);
	await expect(page).toHaveURL(new RegExp(`/g/${GRAPH}/explore$`));
});

test("an analyst sees no admin or modeller start rows", async ({ page }) => {
	await signIn(page, E2E_USER);
	await page.goto("/");
	await expect(row(page, "Open a Graph")).toBeVisible();
	await expect(row(page, "Connect a database")).toHaveCount(0);
	await expect(row(page, "New Graph")).toHaveCount(0);
	await expect(row(page, "Import a model")).toHaveCount(0);
});
