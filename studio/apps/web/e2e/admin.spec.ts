/**
 * The Admin page: a platform admin opens it from the account area, creates a user, deactivates and reactivates them;
 * anyone else has no entry and `/admin` is a not-found page.
 */
import { expect, test } from "@playwright/test";
import { E2E_ADMIN, E2E_USER } from "./account";
import { signIn } from "./users";

test("a platform admin creates a user, deactivates then reactivates them", async ({
	page,
}) => {
	const name = `e2e-managed-${Date.now()}`;
	await signIn(page, E2E_ADMIN);
	await page.getByRole("button", { name: "Admin", exact: true }).click();
	await expect(page).toHaveURL(/\/admin$/);

	// Each person carries the engine's counts over the last days; the admin's own row has the columns.
	await expect(page.getByText(/are the last \d+ days/)).toBeVisible();
	const mine = page.getByRole("row").filter({ hasText: `@${E2E_ADMIN}` });
	await expect(
		page.getByRole("columnheader", { name: "Calls", exact: true }),
	).toBeVisible();
	await expect(mine.getByRole("cell").nth(5)).toHaveText(/^\d[\d,.\s]*$/);

	await page.getByRole("button", { name: "New user" }).click();
	const dialog = page.getByRole("dialog", { name: "New user" });
	await dialog.getByLabel("Username").fill(name);
	await dialog.getByLabel("Email").fill(`${name}@example.com`);
	await dialog.getByLabel("Starting password").fill("starting-password-12");
	await dialog.getByRole("button", { name: "Create user" }).click();

	await page.getByPlaceholder("Search by username, email or name").fill(name);
	const row = page.getByRole("row").filter({ hasText: `@${name}` });
	await expect(row.getByText("Active", { exact: true })).toBeVisible();

	await row.getByRole("button", { name: `Actions for ${name}` }).click();
	await page.getByRole("menuitem", { name: "Deactivate" }).click();
	await expect(row.getByText("Inactive", { exact: true })).toBeVisible();

	await row.getByRole("button", { name: `Actions for ${name}` }).click();
	await page.getByRole("menuitem", { name: "Reactivate" }).click();
	await expect(row.getByText("Active", { exact: true })).toBeVisible();

	await page.getByRole("tab", { name: "Access record" }).click();
	await expect(page).toHaveURL(/\/admin\/access$/);
	await expect(page.getByText("User changed").first()).toBeVisible();
});

test("anyone else has no Admin entry, and /admin is not found", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await expect(
		page.getByRole("button", { name: "Admin", exact: true }),
	).toHaveCount(0);
	await page.goto("/admin");
	await expect(page.getByText("Page isn't here")).toBeVisible();
});
