/**
 * Loads › Bring in what you have: with no loads the empty state offers the modal, which has
 * a Model lane and a Data lane, a Later row, and a Data row that opens the Upload dialog.
 */
import { expect, test } from "@playwright/test";
import { E2E_GRAPH, E2E_USER } from "./account";
import { signIn } from "./users";

test("Loads opens Bring in what you have and its Upload row opens Upload", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto(`/g/${E2E_GRAPH}/model/loads`);
	await expect(page.getByText("No loads yet")).toBeVisible();

	await page.getByRole("button", { name: "Bring in what you have" }).click();
	const modal = page.getByRole("dialog", { name: "Bring in what you have" });
	await expect(modal.getByRole("region", { name: /^Model/ })).toBeVisible();
	await expect(modal.getByRole("region", { name: /^Data/ })).toBeVisible();
	await expect(modal.getByText("SHACL in")).toBeVisible();

	await modal.getByRole("button", { name: /Upload a file/ }).click();
	await expect(
		page
			.getByRole("dialog")
			.getByText(/^Upload/)
			.first(),
	).toBeVisible();
});
