/**
 * Welcome: a user whose password was set for them meets the wizard, five features then the password;
 * a user who chose their own never does, and the password step has no skip.
 */
import { expect, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";
import { signIn, startingUser } from "./users";

const WELCOME_USER = "e2e-welcome";

// The engine CLI starts a process per command, and a reset runs two.
test.setTimeout(90_000);

async function signInWith(
	page: import("@playwright/test").Page,
	username: string,
	password: string,
) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(username);
	await page.getByLabel("Password", { exact: true }).fill(password);
	await page.getByRole("button", { name: "Sign in" }).click();
}

test("a forced-change user walks the wizard, sets a password and lands on Home", async ({
	page,
}) => {
	const starting = startingUser(WELCOME_USER);
	await signInWith(page, WELCOME_USER, starting);

	await expect(page.getByText("Feature 1 of 5")).toBeVisible();
	for (const title of [
		"Your graph database, no copy",
		"Ontology editor",
		"Assistant and live boards",
		"LLM observability",
	]) {
		await page.getByRole("button", { name: "Next" }).click();
		await expect(page.getByRole("heading", { name: title })).toBeVisible();
	}
	await page.getByRole("button", { name: "Set my password" }).click();

	await expect(
		page.getByRole("heading", { name: "Choose your own password" }),
	).toBeVisible();
	await page.getByLabel("Current password").fill(starting);
	await page.getByLabel("New password").fill(E2E_PASSWORD);
	await page.getByLabel("Confirm").fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Change password" }).click();

	await expect(page.getByText(/Welcome( back)?, /)).toBeVisible();
	await expect(page.getByText("Feature 1 of 5")).toHaveCount(0);
});

test("Skip to password jumps to the password step, which has no skip", async ({
	page,
}) => {
	const starting = startingUser(WELCOME_USER);
	await signInWith(page, WELCOME_USER, starting);
	await page.getByRole("button", { name: "Skip to password" }).click();

	await expect(
		page.getByRole("heading", { name: "Choose your own password" }),
	).toBeVisible();
	await expect(
		page.getByRole("button", { name: "Skip to password" }),
	).toHaveCount(0);

	await page.getByLabel("Current password").fill(starting);
	await page.getByLabel("New password").fill("too-short");
	await page.getByLabel("Confirm").fill("too-short");
	await expect(
		page.getByRole("button", { name: "Change password" }),
	).toBeDisabled();
});

test("a user who chose their own password never sees the wizard", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await expect(page.getByText("Feature 1 of 5")).toHaveCount(0);
});
