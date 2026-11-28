/**
 * The header's theme picker: a chosen theme is applied to the page and kept
 * across a reload.
 */
import { expect, type Page, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
}

const html = (page: Page) => page.locator("html");
const open = (page: Page) =>
	page.getByRole("button", { name: "Theme", exact: true }).click();
const row = (page: Page, name: string) =>
	page.getByRole("radio", { name, exact: true });

test("a chosen theme is applied and survives a reload", async ({ page }) => {
	await signIn(page);
	await open(page);
	await row(page, "Ocean").click();
	await expect(html(page)).toHaveAttribute("data-theme", /^ocean-/);

	await page.reload();
	await expect(html(page)).toHaveAttribute("data-theme", /^ocean-/);

	await open(page);
	await page.getByRole("radio", { name: "Dark", exact: true }).click();
	await page.screenshot({
		path: "/private/tmp/claude-501/-Users-ravi-merugu-Projects-invana-invana/24bec348-a70e-4abe-921c-6eea4b9e3b15/scratchpad/theme-menu.png",
	});

	await row(page, "Invana").click();
	await expect(html(page)).toHaveAttribute("data-theme", /^default-/);
});
