import { expect, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

test("a person changes how long their conversations are kept, sees it overridden and resets it", async ({
	page,
}) => {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).not.toHaveURL(/sign-in/);

	await page.goto("/?settings=assistant");
	const settings = page.getByRole("dialog", { name: "Settings" });
	const keep = settings.getByRole("radiogroup", {
		name: "Keep my conversations for",
	});
	// Start from the install default whatever an earlier run left.
	const reset = settings.getByRole("button", { name: "Reset" });
	await expect(reset).toBeVisible();
	if (await reset.isEnabled()) await reset.click();
	await expect(keep.getByRole("radio", { name: "90 days" })).toBeChecked();
	await expect(settings.getByText("Default", { exact: true })).toBeVisible();

	await keep.getByRole("radio", { name: "30 days" }).click();
	await expect(settings.getByText("Overridden")).toBeVisible();
	await page.reload();
	await expect(keep.getByRole("radio", { name: "30 days" })).toBeChecked();

	await settings.getByRole("button", { name: "Conversations" }).click();
	await expect(
		settings.getByText("Kept 30 days after the last turn."),
	).toBeVisible();

	await settings
		.getByRole("button", { name: "Assistant", exact: true })
		.click();
	await settings.getByRole("button", { name: "Reset" }).click();
	await expect(keep.getByRole("radio", { name: "90 days" })).toBeChecked();
	await expect(settings.getByText("Default", { exact: true })).toBeVisible();
});
