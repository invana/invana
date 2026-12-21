/**
 * Health › Conformance on the shared airways Graph: opened from Health › Overview, a check
 * (Check now or Check again) shows the four tiles and the Breaking a rule section.
 */
import { expect, test } from "@playwright/test";
import { E2E_GRAPH, E2E_USER } from "./account";
import { signIn } from "./users";

test("Conformance checks the Graph and shows its tiles", async ({ page }) => {
	await signIn(page, E2E_USER);
	await page.goto(`/g/${E2E_GRAPH}/model/health`);
	await page
		.getByRole("link", { name: /^(Open Conformance|Not checked yet)$/ })
		.first()
		.click();
	await expect(page).toHaveURL(/\/model\/conformance/);
	await expect(
		page.getByRole("heading", { name: "Conformance", level: 1 }),
	).toBeVisible();

	await page.getByRole("button", { name: /^Check (now|again)$/ }).click();

	for (const label of [
		"Nodes breaking a rule",
		"Rules checked",
		"In step",
		"Checked",
	]) {
		await expect(page.getByText(label, { exact: true }).first()).toBeVisible();
	}
	await expect(
		page.getByText("Breaking a rule", { exact: true }),
	).toBeVisible();
});
