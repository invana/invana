/**
 * Govern › History on the shared airways Graph: the year grid and at least one
 * event row, grouped by day; an Action filter in the tree narrows the list; and
 * a type's History tab opens (its rows are the draft edits made to it).
 */
import { expect, test } from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";
import { signIn } from "./users";

const API = "http://localhost:8200";

/** Make and delete a model as `e2e`, so the Graph has governance events written now, whatever else ran before. */
async function makeEvents() {
	const json = { "content-type": "application/json" };
	const login = await fetch(`${API}/api/auth/login`, {
		method: "POST",
		headers: json,
		body: JSON.stringify({ username: E2E_USER, password: E2E_PASSWORD }),
	});
	const { access_token } = (await login.json()) as { access_token: string };
	const headers = { ...json, authorization: `Bearer ${access_token}` };
	const at = `${API}/api/graphs/${E2E_GRAPH}/models`;
	const name = `zzhistory${Date.now()}`;
	await fetch(at, { method: "POST", headers, body: JSON.stringify({ name }) });
	await fetch(`${at}/${name}`, { method: "DELETE", headers });
}

test("History shows the year grid and the Graph's events, and a type has a History tab", async ({
	page,
}) => {
	await makeEvents();
	await signIn(page, E2E_USER);

	await page.goto(`/g/${E2E_GRAPH}/model/history`);
	await expect(page.getByRole("heading", { name: "History" })).toBeVisible();
	await expect(page.getByText("Governance events per day")).toBeVisible();
	await expect(page.getByRole("button", { name: "Export CSV" })).toBeVisible();
	await expect(page.getByRole("row").nth(1)).toBeVisible();
	await expect(
		page.getByText(/^(Today|Yesterday)$|\d{4}$/).first(),
	).toBeVisible();

	// A filter in the tree narrows the list to the published versions.
	await page.getByRole("link", { name: "Models", exact: true }).click();
	await expect(page).toHaveURL(/action=models/);
	await expect(
		page.getByText(/^Deleted the model zzhistory/).first(),
	).toBeVisible();
	await expect(page.getByText(/^Published /)).toHaveCount(0);

	// The CSV downloads with the same filters.
	const download = page.waitForEvent("download");
	await page.getByRole("button", { name: "Export CSV" }).click();
	expect((await download).suggestedFilename()).toMatch(/history\.csv$/);

	// A type's History tab.
	await page.goto(`/g/${E2E_GRAPH}/model/models/AirRoutes?tab=types`);
	await page
		.getByRole("link", { name: /^airport/ })
		.first()
		.click();
	await page.getByRole("tab", { name: "History" }).click();
	await expect(page).toHaveURL(/tab=history/);
	await expect(
		page
			.getByRole("columnheader", { name: "Became" })
			.or(page.getByText("No edits recorded")),
	).toBeVisible();
});
