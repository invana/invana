import { expect, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

test("a person adds S3 from the catalog, checks it, saves it, opens Files and reads rows", async ({
	page,
}) => {
	const name = `e2e-s3-${Date.now()}`;
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();

	await page.goto("/?settings=connections/new");
	const settings = page.getByRole("dialog", { name: "Settings" });
	await expect(settings.getByText("Files", { exact: true })).toBeVisible();
	await settings.getByRole("button", { name: /^S3/ }).click();
	await settings.getByLabel("Name", { exact: true }).fill(name);
	await settings.getByLabel("Bucket").fill("e2e-files");
	await settings.getByLabel("Endpoint URL").fill("http://localhost:9002");
	await settings.getByLabel("Access key ID").fill("invana-test");
	await settings.getByLabel("Secret access key").fill("testpassword");
	await settings.getByRole("button", { name: "Check", exact: true }).click();
	await expect(
		settings.getByRole("status").filter({ hasText: "Connected" }),
	).toBeVisible();
	await settings.getByRole("button", { name: "Save" }).click();

	await settings.getByRole("tab", { name: "Files" }).click();
	await settings.getByRole("cell", { name: "people.csv" }).click();
	await expect(settings.getByRole("cell", { name: "Grace" })).toBeVisible();

	await settings.getByRole("tab", { name: "Advanced" }).click();
	await settings.getByRole("button", { name: "Delete connection" }).click();
	await settings.getByLabel("Type the name to confirm").fill(name);
	await settings.getByRole("button", { name: "Delete", exact: true }).click();
	await expect(page).toHaveURL(/[?&]settings=connections$/);
});
