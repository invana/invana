/**
 * The header's Graph and World pickers: on Home the Graph reads "No Graph" and
 * there is no World; choosing a Graph opens Explore, and both pickers sit in
 * the header (never the tree column) in every product. Reads only.
 */
import { expect, type Page, test } from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD } from "./account";

const GRAPH = process.env.E2E_GRAPH ?? "airways";

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_ADMIN);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_ADMIN }).waitFor();
}

const graphTrigger = (page: Page) =>
	page.getByRole("button", { name: "Graph", exact: true });
const worldTrigger = (page: Page) =>
	page.getByRole("button", { name: "World", exact: true });

test("the pickers sit in the header and a Graph opens in the product", async ({
	page,
}) => {
	await signIn(page);
	await page.goto("/");
	await expect(graphTrigger(page)).toContainText("No Graph");
	await expect(worldTrigger(page)).toHaveCount(0);

	await graphTrigger(page).click();
	await page
		.getByRole("menuitemradio", { name: new RegExp(`^${GRAPH}`) })
		.click();
	await expect(page).toHaveURL(new RegExp(`/g/${GRAPH}/explore`));
	await expect(worldTrigger(page)).toBeVisible();

	const header = page.getByRole("navigation", { name: "Breadcrumb" });
	await expect(header.getByRole("button", { name: "Graph" })).toBeVisible();
	await expect(header.getByRole("button", { name: "World" })).toBeVisible();
	// exactly one of each on the page, so none in the tree column
	await expect(graphTrigger(page)).toHaveCount(1);
	await expect(worldTrigger(page)).toHaveCount(1);

	await page.goto(`/g/${GRAPH}/model`);
	await expect(header.getByRole("button", { name: "Graph" })).toBeVisible();
	await expect(header.getByRole("button", { name: "World" })).toBeVisible();
	await expect(graphTrigger(page)).toHaveCount(1);

	await worldTrigger(page).click();
	const others = page.getByRole("menuitemradio");
	if ((await others.count()) > 1) {
		await others.last().click();
		await expect(page).toHaveURL(/\?world=/);
	} else {
		await page.keyboard.press("Escape");
	}
});

test("All Graphs on Home leaves the Graph and hides the World", async ({
	page,
}) => {
	await signIn(page);
	await page.goto(`/g/${GRAPH}/explore`);
	await graphTrigger(page).click();
	await page.getByText("All Graphs on Home").click();
	await expect(page).toHaveURL(/\/$/);
	await expect(worldTrigger(page)).toHaveCount(0);
});
