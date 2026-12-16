/**
 * The header's Graph switcher, and the World off the header: on Home the Graph reads "Choose a Graph"; choosing a Graph
 * opens its last place (else Explore); the header never shows the World, which a new board picks on Explore's empty page.
 * Reads only.
 */
import { expect, type Page, test } from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
}

const graphTrigger = (page: Page) =>
	page.getByRole("button", { name: "Graph", exact: true });
const worldTrigger = (page: Page) =>
	page.getByRole("button", { name: "World", exact: true });

test("the Graph switcher sits in the header and a Graph opens in the product", async ({
	page,
}) => {
	await signIn(page);
	await page.goto("/");
	await expect(graphTrigger(page)).toContainText("Choose a Graph");
	await expect(worldTrigger(page)).toHaveCount(0);

	await graphTrigger(page).click();
	await page
		.getByRole("menuitemradio", { name: new RegExp(`^${E2E_GRAPH}`) })
		.click();
	// opens at the Graph's last place, else Explore
	await expect(page).toHaveURL(new RegExp(`/g/${E2E_GRAPH}/`));
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	const header = page.getByRole("navigation").first();
	await expect(header.getByRole("button", { name: "Graph" })).toBeVisible();
	await expect(graphTrigger(page)).toHaveCount(1);

	// With no board open, the World a new board starts in is picked on the page.
	const newWorld = page.getByRole("button", { name: "World for a new board" });
	await expect(newWorld).toBeVisible();
	if (await newWorld.isEnabled()) {
		await newWorld.click();
		await page.getByRole("menuitemradio").last().click();
		await expect(page).toHaveURL(/\?world=/);
	}
});

test("the header never shows the World", async ({ page }) => {
	await signIn(page);
	for (const product of ["model", "explore"]) {
		await page.goto(`/g/${E2E_GRAPH}/${product}`);
		await expect(graphTrigger(page)).toBeVisible();
		await expect(worldTrigger(page)).toHaveCount(0);
	}
});

test("All Graphs on Home leaves the Graph and hides the World", async ({
	page,
}) => {
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	await graphTrigger(page).click();
	await page.getByText("All Graphs on Home").click();
	await expect(page).toHaveURL(/\/$/);
	await expect(worldTrigger(page)).toHaveCount(0);
});
