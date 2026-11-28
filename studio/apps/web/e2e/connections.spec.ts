import { expect, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

test("a person connects Neo4j from the catalog, sees what it holds, browses it, and deletes it", async ({
	page,
}) => {
	const name = `e2e-graph-${Date.now()}`;
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();

	await page.getByRole("button", { name: E2E_USER }).click();
	const settings = page.getByRole("dialog", { name: "Settings" });
	await settings.getByRole("button", { name: "Connections" }).click();
	await settings.getByRole("button", { name: "Add a connection" }).click();
	await expect(page).toHaveURL(/[?&]settings=connections\/new$/);

	await settings.getByRole("button", { name: /^Neo4j/ }).click();
	await expect(page).toHaveURL(/[?&]settings=connections\/new\/neo4j$/);
	await settings.getByLabel("Name", { exact: true }).fill(name);
	await settings.getByLabel("URI").fill("bolt://localhost:7688");
	await settings.getByLabel("Password", { exact: true }).fill("testpassword");
	await settings.getByRole("button", { name: "Check", exact: true }).click();
	await expect(
		settings.getByRole("status").filter({ hasText: "Connected" }),
	).toBeVisible();
	await settings.getByRole("button", { name: "Save" }).click();

	await expect(page).toHaveURL(/[?&]settings=connections\/[\w-]{36}$/);
	await expect(settings.getByText("What it holds")).toBeVisible(); // the engine's board, drawn
	await expect(settings.getByText("Nodes", { exact: true })).toBeVisible();

	await settings.getByRole("tab", { name: "Sample" }).click();
	await expect(page).toHaveURL(/[?&]settings=connections\/[\w-]{36}\/sample$/);
	await settings.getByRole("cell", { name: "Person", exact: true }).click();
	await expect(settings.getByRole("cell", { name: "Grace" })).toBeVisible();

	await settings.getByRole("tab", { name: "Usage" }).click(); // the reads above, counted by the engine
	await expect(settings.getByText("By tool")).toBeVisible();
	await expect(settings.getByText("read_records")).toBeVisible();

	await settings.getByRole("tab", { name: "Advanced" }).click();
	await settings.getByRole("button", { name: "Delete connection" }).click();
	await settings.getByLabel("Type the name to confirm").fill(name);
	await settings.getByRole("button", { name: "Delete", exact: true }).click();
	await expect(page).toHaveURL(/[?&]settings=connections$/);
	await expect(settings.getByRole("button", { name, exact: true })).toHaveCount(
		0,
	);
});
