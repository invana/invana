import { expect, test } from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD } from "./account";

const MCP_URL = "http://127.0.0.1:8199/mcp";

test("an admin connects an MCP server, allows a write tool, and calls a read tool", async ({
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
	await settings.getByRole("button", { name: "New connection" }).click();
	await settings.getByRole("button", { name: /^MCP server/ }).click();
	await settings.getByLabel("Name", { exact: true }).fill(name);
	await settings.getByLabel("URL").fill(MCP_URL);
	await settings.getByLabel("Token").fill("test-token");
	await settings.getByRole("button", { name: "Test" }).click();
	await expect(settings.getByRole("status")).toContainText("Connected");
	await settings.getByRole("button", { name: "Save" }).click();

	await expect(settings.getByLabel("Allow find_flight")).toBeChecked();
	const cancel = settings.getByLabel("Allow cancel_flight");
	await expect(cancel).not.toBeChecked();
	await cancel.click();
	await expect(cancel).toBeChecked();

	await settings.getByRole("button", { name: "Try find_flight" }).click();
	const trying = page.getByRole("dialog", { name: "Try find_flight" });
	await trying.getByLabel("Code *").fill("BA1");
	await trying.getByRole("button", { name: "Call" }).click();
	await expect(trying.getByRole("region", { name: "Result" })).toContainText(
		'"to": "JFK"',
	);
	await trying.getByRole("button", { name: "Close" }).first().click();

	await settings.getByRole("button", { name: `More for ${name}` }).click();
	await page.getByRole("menuitem", { name: "Delete" }).click();
	await page
		.getByRole("alertdialog")
		.getByRole("button", { name: "Delete" })
		.click();
	await expect(page).toHaveURL(/[?&]settings=connections$/);
});
