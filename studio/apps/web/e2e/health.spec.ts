/**
 * Health › Performance and Usage on the shared airways Graph: drawing a type in Explore
 * runs a plan the engine records, so the Queries tile grows, the shape opens with its
 * callers and advice, and Usage counts the `airport` type and the model's queries in the
 * Health tree. The board the draw makes is deleted afterwards. Numbers are asserted loosely
 * because other specs add runs too.
 */
import { expect, type Page, test } from "@playwright/test";
import { E2E_GRAPH, E2E_USER } from "./account";
import { signIn } from "./users";

const MODEL = "AirRoutes";
const performance = `/g/${E2E_GRAPH}/model/performance?model=${MODEL}`;

/** The number in the Queries tile of the page being shown. */
async function queriesTile(page: Page): Promise<number> {
	const label = page.getByText("Queries", { exact: true }).first();
	await expect(label).toBeVisible();
	const text = await label.locator("xpath=..").innerText();
	return Number(
		text
			.replace(/Queries/, "")
			.match(/[\d,]+/)?.[0]
			.replace(/,/g, ""),
	);
}

test("a drawn type shows in Performance and Usage, and its shape opens with advice", async ({
	page,
}) => {
	test.setTimeout(120_000);
	await signIn(page, E2E_USER);

	await page.goto(performance);
	await expect(page.getByText("Query shapes")).toBeVisible();
	const before = await queriesTile(page);

	// Draw a type in Explore, so a plan runs and is recorded; then delete its board.
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	await page.getByRole("button", { name: "Model explorer" }).click();
	await page.getByRole("button", { name: /^airport / }).click();
	await expect(page).toHaveURL(/\/explore\/boards\//);
	await expect(page.getByText(/Read \d{1,2}:\d{2}.* · just now/)).toBeVisible();
	// Delete sits in the board's ⋯ menu, beside Fork.
	await page.getByRole("button", { name: "Board menu" }).click();
	await page.getByText("Delete board", { exact: true }).click();
	const dialog = page.getByRole("alertdialog");
	await dialog.getByRole("button", { name: "Delete board" }).click();
	await expect(dialog).toBeHidden();

	// Performance: the shapes table has rows and the tile grew.
	await page.goto(`/g/${E2E_GRAPH}/model`);
	await page.getByRole("button", { name: "Performance" }).first().click();
	await expect(page).toHaveURL(/\/model\/performance/);
	const shapes = page
		.getByRole("table")
		.filter({ has: page.getByRole("columnheader", { name: "Shape" }) });
	await expect(shapes.getByRole("row")).not.toHaveCount(1);
	await expect.poll(() => queriesTile(page)).toBeGreaterThan(before);

	// A shape opens with its callers and advice; the index is never added.
	await shapes.getByRole("row").nth(1).getByRole("button").first().click();
	const shape = page.getByRole("region", { name: "A query shape" });
	await expect(shape.getByText("Callers")).toBeVisible();
	await expect(
		shape
			.getByText(/Add index|No filters, so no index to advise|No advice/)
			.first(),
	).toBeVisible();

	// Usage: the airport type was read, and the Health tree counts the model's queries.
	await page.getByRole("button", { name: "Usage" }).first().click();
	await expect(page).toHaveURL(/\/model\/usage/);
	await expect(page.getByText("Each type")).toBeVisible();
	const airport = page.getByRole("row", { name: /^airport / });
	await expect(airport).toBeVisible();
	const runs = Number(
		(await airport.getByRole("cell").nth(1).innerText()).replace(/,/g, ""),
	);
	expect(runs).toBeGreaterThanOrEqual(1);
	await expect(page.getByText(/[\d,]+ queries/).first()).toBeVisible();
});

test("Health opens on its Overview, and Loads shows its activity grid", async ({
	page,
}) => {
	await signIn(page, E2E_USER);

	await page.goto(`/g/${E2E_GRAPH}/model`);
	await page.getByRole("button", { name: "Overview" }).first().click();
	await expect(page).toHaveURL(/\/model\/health/);
	await expect(
		page.getByRole("heading", { level: 1, name: "Health" }),
	).toBeVisible();
	for (const label of [
		"Drift",
		"Nodes breaking a rule",
		"Queries, 30 days",
		"p95, 30 days",
	])
		await expect(page.getByText(label, { exact: true }).first()).toBeVisible();
	const grid = page.getByRole("region", { name: "Queries per day" });
	await expect(grid).toBeVisible();
	await expect(grid.getByText(/the last 53 weeks/)).toBeVisible();

	await page.goto(`/g/${E2E_GRAPH}/model/loads`);
	await expect(
		page.getByRole("region", { name: "Records written per day" }),
	).toBeVisible();
});
