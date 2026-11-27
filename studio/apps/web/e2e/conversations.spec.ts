import { expect, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

test("Settings › Conversations lists the person's own conversations and a filter that matches nothing says so and clears", async ({
	page,
}) => {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).not.toHaveURL(/sign-in/);

	await page.goto("/?settings=conversations");
	const settings = page.getByRole("dialog", { name: "Settings" });
	await expect(
		settings.getByRole("button", { name: "Conversations" }),
	).toHaveAttribute("aria-current", "page");

	// Either their conversations or the empty state: never an error.
	await expect(settings.getByRole("alert")).toBeHidden();
	await expect(
		settings
			.getByText("No conversations yet")
			.or(settings.getByRole("row").nth(1)),
	).toBeVisible();

	await settings
		.getByPlaceholder("Find a conversation")
		.fill("zz-no-conversation-has-this-title");
	await expect(settings.getByText("No conversation matches")).toBeVisible();

	await settings.getByRole("button", { name: "Clear filters" }).first().click();
	await expect(settings.getByText("No conversation matches")).toBeHidden();
});
