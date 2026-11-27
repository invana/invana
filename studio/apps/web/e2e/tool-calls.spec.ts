import { expect, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

test("a person reads their own tool calls, filters them and opens one in the sheet", async ({
	page,
}) => {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).not.toHaveURL(/sign-in/);

	// Needs calls of the person's own in the last 30 days, which the dev stack's earlier use leaves.
	await page.goto("/?settings=calls");
	const settings = page.getByRole("dialog", { name: "Settings" });
	await expect(settings.getByText(/\d+ calls match/)).toBeVisible();

	await settings.getByPlaceholder("Search by tool").fill("zzz-no-such-tool");
	await expect(settings.getByText("0 calls match")).toBeVisible();
	await settings.getByPlaceholder("Search by tool").fill("");
	await expect(settings.getByText(/^[1-9][\d,]* calls match/)).toBeVisible();

	await settings.getByRole("row").nth(1).click();
	const sheet = page.getByRole("dialog").last();
	await expect(sheet.getByText("Argument keys")).toBeVisible();
	await expect(sheet.getByText("Connection and tool")).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(settings.getByText(/\d+ calls match/)).toBeVisible();
});
