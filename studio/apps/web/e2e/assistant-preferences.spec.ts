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
	const reset = settings.getByRole("button", { name: "Reset", exact: true });
	await expect(reset).toBeVisible();
	if (await reset.isEnabled()) await reset.click();
	await expect(keep.getByRole("radio", { name: "90 days" })).toBeChecked();
	await expect(
		settings.getByText("Default", { exact: true }).last(),
	).toBeVisible();

	await keep.getByRole("radio", { name: "30 days" }).click();
	await expect(settings.getByText("Overridden").last()).toBeVisible();
	await page.reload();
	await expect(keep.getByRole("radio", { name: "30 days" })).toBeChecked();

	await settings
		.getByRole("button", { name: "Conversations", exact: true })
		.click();
	await expect(
		settings.getByText("Kept 30 days after the last turn."),
	).toBeVisible();

	await settings
		.getByRole("button", { name: "Assistant", exact: true })
		.click();
	await settings.getByRole("button", { name: "Reset", exact: true }).click();
	await expect(keep.getByRole("radio", { name: "90 days" })).toBeChecked();
	await expect(
		settings.getByText("Default", { exact: true }).last(),
	).toBeVisible();
});

test("a person limits a turn, is stopped at a value out of range, and resets it", async ({
	page,
}) => {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).not.toHaveURL(/sign-in/);

	await page.goto("/?settings=assistant");
	const settings = page.getByRole("dialog", { name: "Settings" });
	const steps = settings.getByLabel("Most tool calls in a turn");
	const save = settings.getByRole("button", {
		name: "Save Most tool calls in a turn",
	});
	const reset = settings.getByRole("button", {
		name: "Reset Most tool calls in a turn",
	});
	// Start from the install default whatever an earlier run left.
	await expect(reset).toBeVisible();
	if (await reset.isEnabled()) await reset.click();
	await expect(reset).toBeDisabled();

	await steps.fill("41");
	await expect(save).toBeDisabled();
	await steps.fill("3");
	await save.click();
	await page.reload();
	await expect(steps).toHaveValue("3");
	await expect(reset).toBeEnabled();

	await reset.click();
	await expect(reset).toBeDisabled();
	await expect(steps).toHaveValue("12");
});

test("Settings › Assistant has a default LLM for each job", async ({
	page,
}) => {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).not.toHaveURL(/sign-in/);

	await page.goto("/?settings=assistant");
	const settings = page.getByRole("dialog", { name: "Settings" });
	for (const job of ["Assistant", "Drafting models", "Explaining queries"]) {
		await expect(settings.getByLabel(job, { exact: true })).toBeVisible();
	}
	await settings.getByRole("combobox", { name: "Assistant" }).click();
	await expect(page.getByRole("option", { name: "None" })).toBeVisible();
});
