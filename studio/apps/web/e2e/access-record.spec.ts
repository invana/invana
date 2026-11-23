import { expect, test } from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD } from "./account";

test("an admin sees their own sign-in in the access record, and Back and a reload reopen it", async ({
	page,
}) => {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_ADMIN);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();

	await page.getByRole("button", { name: E2E_ADMIN }).click();
	await page.getByRole("menuitem", { name: "Access record" }).click();

	await expect(page).toHaveURL(/[?&]settings=access$/);
	const settings = page.getByRole("dialog", { name: "Settings" });
	const own = settings.getByRole("row").filter({ hasText: E2E_ADMIN }).first();
	await expect(own).toContainText("Signed in");

	await page.keyboard.press("Escape");
	await expect(settings).toBeHidden();
	await page.goBack();
	await expect(page).toHaveURL(/[?&]settings=access$/);
	await expect(
		settings.getByRole("button", { name: "Access record" }),
	).toHaveAttribute("aria-current", "page");

	await page.reload();
	await expect(
		settings.getByRole("button", { name: "Access record" }),
	).toHaveAttribute("aria-current", "page");
	await expect(
		settings.getByRole("row").filter({ hasText: E2E_ADMIN }).first(),
	).toBeVisible();
});
