import { expect, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

test("a person adds PostgreSQL from the catalog, checks it, saves it, opens Datasets and reads rows", async ({
	page,
}) => {
	const name = `e2e-sql-${Date.now()}`;
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();

	await page.goto("/?settings=connections/new");
	const settings = page.getByRole("dialog", { name: "Settings" });
	await expect(settings.getByText("SQL databases")).toBeVisible();
	await settings.getByRole("button", { name: /^PostgreSQL/ }).click();
	await settings.getByLabel("Name", { exact: true }).fill(name);
	await settings.getByLabel("Host").fill("localhost");
	await settings.getByLabel("Port").fill("5433");
	await settings.getByLabel("Database").fill("e2e");
	await settings.getByLabel("Password", { exact: true }).fill("testpassword");
	await settings.getByLabel("SSL").click();
	await page.getByRole("option", { name: "disable" }).click();
	await settings.getByRole("button", { name: "Check", exact: true }).click();
	await expect(
		settings.getByRole("status").filter({ hasText: "Connected" }),
	).toBeVisible();
	await settings.getByRole("button", { name: "Save" }).click();

	await settings.getByRole("tab", { name: "Datasets" }).click();
	await settings.getByRole("cell", { name: "public.e2e_people" }).click();
	await expect(settings.getByRole("cell", { name: "Grace" })).toBeVisible();

	await settings.getByRole("tab", { name: "Advanced" }).click();
	await settings.getByRole("button", { name: "Delete connection" }).click();
	await settings.getByLabel("Type the name to confirm").fill(name);
	await settings.getByRole("button", { name: "Delete", exact: true }).click();
	await expect(page).toHaveURL(/[?&]settings=connections$/);
});
