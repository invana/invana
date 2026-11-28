import { execFileSync } from "node:child_process";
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

test("a conversation opens into its trace, a call opens in the sheet, and deleting it asks first", async ({
	page,
}) => {
	const engine = new URL("../../../../engine", import.meta.url).pathname;
	const seed = new URL("./seed_conversation.py", import.meta.url).pathname;
	execFileSync("uv", ["run", "python", seed], { cwd: engine, stdio: "pipe" });

	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).not.toHaveURL(/sign-in/);

	await page.goto("/?settings=conversations");
	const settings = page.getByRole("dialog", { name: "Settings" });
	await settings.getByPlaceholder("Find a conversation").fill("E2E trace seed");
	await settings.getByRole("button", { name: "Open E2E trace seed" }).click();

	// Four kinds of time, each its own row.
	await expect(settings.getByText("Thinking").first()).toBeVisible();
	await expect(settings.getByText("read_model")).toBeVisible();
	await expect(settings.getByText("Approval", { exact: true })).toBeVisible();
	await expect(settings.getByText("Idle", { exact: true })).toBeVisible();

	await settings.getByRole("button", { name: /propose_step/ }).click();
	const sheet = page.getByRole("dialog", { name: "propose_step" });
	await expect(sheet.getByText("Add a rank", { exact: true })).toBeVisible();
	await expect(sheet.getByText("1 accepted")).toBeVisible();
	await expect(sheet.getByText(/Before/)).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(sheet).toBeHidden();

	// Continue goes back into the conversation in the assistant, and Back returns here.
	await settings
		.getByRole("button", { name: "Continue in assistant" })
		.first()
		.click();
	await expect(page).toHaveURL(/\/model/);
	await expect(page.getByText("Add a rank to airports").first()).toBeVisible();
	await page.goBack();
	await expect(
		settings.getByRole("button", { name: "Open E2E trace seed" }),
	).toBeVisible();

	await settings
		.getByRole("button", { name: "Actions for E2E trace seed" })
		.click();
	await page.getByRole("menuitem", { name: "Delete" }).click();
	await expect(
		settings.getByText(/Its turns and tool calls go with it/),
	).toBeVisible();
	await settings.getByRole("button", { name: "Delete conversation" }).click();
	await expect(
		settings.getByRole("button", { name: "Open E2E trace seed" }),
	).toBeHidden();
});

test("a running conversation is Live and Stop ends its turn", async ({
	page,
}) => {
	const engine = new URL("../../../../engine", import.meta.url).pathname;
	const seed = new URL("./seed_conversation.py", import.meta.url).pathname;
	execFileSync("uv", ["run", "python", seed], { cwd: engine, stdio: "pipe" });

	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).not.toHaveURL(/sign-in/);

	await page.goto("/?settings=conversations");
	const settings = page.getByRole("dialog", { name: "Settings" });
	await settings
		.getByPlaceholder("Find a conversation")
		.fill("E2E running seed");
	await settings.getByRole("button", { name: "Open E2E running seed" }).click();
	await expect(settings.getByText("Live", { exact: true })).toBeVisible();
	await expect(settings.getByText("read_model")).toBeVisible();

	await settings.getByRole("button", { name: "Stop" }).click();
	await expect(settings.getByText("Live", { exact: true })).toBeHidden();
	await expect(settings.getByText("stopped").first()).toBeVisible();

	await settings
		.getByRole("button", { name: "Actions for E2E running seed" })
		.click();
	await page.getByRole("menuitem", { name: "Delete" }).click();
	await settings.getByRole("button", { name: "Delete conversation" }).click();
	await expect(
		settings.getByRole("button", { name: "Open E2E running seed" }),
	).toBeHidden();
});
