import { expect, test } from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD } from "./account";

test("a person sees their own sign-in in Activity, and Back and a reload reopen it", async ({
	page,
}) => {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_ADMIN);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();

	await page.getByRole("button", { name: E2E_ADMIN }).click();
	await page.getByRole("menuitem", { name: "Settings" }).click();
	const settings = page.getByRole("dialog", { name: "Settings" });
	await settings.getByRole("button", { name: "Activity" }).click();

	await expect(page).toHaveURL(/[?&]settings=activity$/);
	const signedIn = settings
		.getByRole("row")
		.filter({ hasText: "Signed in" })
		.first();
	await expect(signedIn).toBeVisible();

	await page.keyboard.press("Escape");
	await expect(settings).toBeHidden();
	await page.goBack();
	await expect(page).toHaveURL(/[?&]settings=activity$/);
	await expect(
		settings.getByRole("button", { name: "Activity" }),
	).toHaveAttribute("aria-current", "page");

	await page.reload();
	await expect(
		settings.getByRole("button", { name: "Activity" }),
	).toHaveAttribute("aria-current", "page");
	await expect(
		settings.getByRole("row").filter({ hasText: "Signed in" }).first(),
	).toBeVisible();
});
