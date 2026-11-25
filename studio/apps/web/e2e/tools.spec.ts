import { expect, test } from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD } from "./account";

const MCP_URL = "http://127.0.0.1:8199/mcp";

test("an admin connects an MCP server, signs in with OAuth, switches a tool on per role, tries it and returns to the defaults", async ({
	page,
}) => {
	const name = `e2e-tools-${Date.now()}`;
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_ADMIN);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();

	await page.getByRole("button", { name: E2E_ADMIN }).click();
	await page.getByRole("menuitem", { name: "Settings" }).click();
	const settings = page.getByRole("dialog", { name: "Settings" });
	await settings.getByRole("button", { name: "Connections" }).click();
	await settings.getByRole("button", { name: "Add a connection" }).click();
	await settings.getByRole("button", { name: /^MCP server/ }).click();
	await settings.getByLabel("Name", { exact: true }).fill(name);
	await settings.getByLabel("URL").fill(MCP_URL);
	// The test server approves every sign-in: the window lands on the engine's callback and closes.
	const window = page.waitForEvent("popup");
	await settings.getByRole("button", { name: "Sign in", exact: true }).click();
	await (await window).waitForEvent("close");
	await expect(
		settings.getByRole("status").filter({ hasText: "Signed in as 127.0.0.1" }),
	).toBeVisible();
	await settings.getByRole("button", { name: "Check", exact: true }).click();
	await expect(
		settings.getByRole("status").filter({ hasText: "Connected" }),
	).toBeVisible();
	await settings.getByRole("button", { name: "Save" }).click();
	await settings.getByRole("tab", { name: "Tools" }).click();

	const forAnalysts = settings.getByLabel("find_flight for Analysts");
	await expect(forAnalysts).not.toBeChecked(); // an arbitrary server's tools start off
	// a destructive tool is a warning, not an Admin-only cap: switchable, off by default
	const cancelForAnalysts = settings.getByLabel("cancel_flight for Analysts");
	await expect(cancelForAnalysts).toBeEnabled();
	await expect(cancelForAnalysts).not.toBeChecked();
	await expect(
		settings
			.getByRole("row", { name: /^cancel_flight /u })
			.getByText("Destructive", { exact: true }),
	).toBeVisible();
	await settings.getByLabel("find_flight for Admins").click();
	await expect(settings.getByLabel("find_flight for Admins")).toBeChecked();
	await forAnalysts.click();
	await expect(forAnalysts).toBeChecked();

	await settings.getByRole("button", { name: "Try find_flight" }).click();
	const trying = page.getByRole("dialog", { name: "Try find_flight" });
	await trying.getByLabel("Code *").fill("BA1");
	await trying.getByRole("button", { name: "Call" }).click();
	await expect(trying.getByRole("region", { name: "Result" })).toContainText(
		'"to": "JFK"',
	);
	await trying.getByRole("button", { name: "Close" }).first().click();

	await settings.getByRole("button", { name: "Back to the defaults" }).click();
	await expect(forAnalysts).not.toBeChecked();

	await settings.getByRole("tab", { name: "Advanced" }).click();
	await settings.getByRole("button", { name: "Delete connection" }).click();
	await settings.getByRole("button", { name: "Delete", exact: true }).click();
	await expect(page).toHaveURL(/[?&]settings=connections$/);
});
