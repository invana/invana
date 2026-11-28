import { expect, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

async function signIn(page: import("@playwright/test").Page, password: string) {
	await page.goto("/");
	await expect(page).toHaveURL(/\/sign-in$/);
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(password);
	await page.getByRole("button", { name: "Sign in" }).click();
}

test("sign in, see your name, sign out", async ({ page }) => {
	await signIn(page, E2E_PASSWORD);
	await expect(
		page.getByText(new RegExp(`Welcome( back)?, ${E2E_USER}`)),
	).toBeVisible();

	await page.getByRole("button", { name: E2E_USER }).click();
	await page.getByRole("button", { name: "Sign out" }).click();

	await expect(page).toHaveURL(/\/sign-in$/);
});

test("a wrong password is refused", async ({ page }) => {
	await signIn(page, "not-the-password");

	await expect(page.getByText("Invalid username or password.")).toBeVisible();
	await expect(page).toHaveURL(/\/sign-in$/);
});
