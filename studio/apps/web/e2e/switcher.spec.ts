/**
 * The header's Graph and World pickers: on Home the Graph reads "No Graph" and
 * there is no World; choosing a Graph opens its last place (else Explore), and both pickers sit in
 * the header (never the tree column) in every product. Reads only.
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

test("the pickers sit in the header and a Graph opens in the product", async ({
	page,
}) => {
	await signIn(page);
	await page.goto("/");
	await expect(graphTrigger(page)).toContainText("No Graph");
	await expect(worldTrigger(page)).toHaveCount(0);

	await graphTrigger(page).click();
	await page
		.getByRole("menuitemradio", { name: new RegExp(`^${E2E_GRAPH}`) })
		.click();
	// opens at the Graph's last place, else Explore
	await expect(page).toHaveURL(new RegExp(`/g/${E2E_GRAPH}/`));
	await expect(worldTrigger(page)).toBeVisible();

	const header = page.getByRole("navigation").first();
	await expect(header.getByRole("button", { name: "Graph" })).toBeVisible();
	await expect(header.getByRole("button", { name: "World" })).toBeVisible();
	// exactly one of each on the page, so none in the tree column
	await expect(graphTrigger(page)).toHaveCount(1);
	await expect(worldTrigger(page)).toHaveCount(1);

	await page.goto(`/g/${E2E_GRAPH}/model`);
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
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	await graphTrigger(page).click();
	await page.getByText("All Graphs on Home").click();
	await expect(page).toHaveURL(/\/$/);
	await expect(worldTrigger(page)).toHaveCount(0);
});
