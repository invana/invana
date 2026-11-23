import { expect, test } from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD } from "./account";

test("an admin adds a graph connection, browses it, and deletes it", async ({
	page,
}) => {
	const name = `e2e-graph-${Date.now()}`;
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_ADMIN);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();

	await page.getByRole("button", { name: E2E_ADMIN }).click();
	await page.getByRole("menuitem", { name: "Settings" }).click();
	const settings = page.getByRole("dialog", { name: "Settings" });
	await settings.getByRole("button", { name: "Connections" }).click();
	await settings.getByRole("button", { name: "Add connection" }).click();
	await settings.getByLabel("Source kind").click();
	await page.getByRole("option", { name: "Neo4j" }).click();
	await settings.getByLabel("Name", { exact: true }).fill(name);
	await settings.getByLabel("URI").fill("bolt://localhost:7688");
	await settings.getByLabel("Password", { exact: true }).fill("testpassword");
	await settings.getByRole("button", { name: "Test" }).click();
	await expect(settings.getByText(/^Connected to Neo4j/)).toBeVisible();
	await settings.getByRole("button", { name: "Save" }).click();

	const row = settings.getByRole("row").filter({ hasText: name });
	await row.getByRole("button", { name: "Open" }).click();
	await expect(page).toHaveURL(/[?&]settings=connections\/[\w-]+$/);
	await settings.getByRole("cell", { name: "Person", exact: true }).click();
	await expect(settings.getByRole("cell", { name: "Grace" })).toBeVisible();

	await page.goBack();
	await expect(page).toHaveURL(/[?&]settings=connections$/);
	await settings
		.getByRole("row")
		.filter({ hasText: name })
		.getByRole("button", { name: "Delete" })
		.click();
	await page
		.getByRole("alertdialog")
		.getByRole("button", { name: "Delete" })
		.click();
	await expect(settings.getByRole("row").filter({ hasText: name })).toHaveCount(
		0,
	);
});
