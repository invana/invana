import { expect, test } from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD } from "./account";

test("an admin sees their own sign-in in the access record", async ({
	page,
}) => {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_ADMIN);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();

	await page.getByRole("button", { name: E2E_ADMIN }).click();
	await page.getByRole("menuitem", { name: "Access record" }).click();

	await expect(page).toHaveURL(/\/access$/);
	const own = page.getByRole("row").filter({ hasText: E2E_ADMIN }).first();
	await expect(own).toContainText("Signed in");
});
