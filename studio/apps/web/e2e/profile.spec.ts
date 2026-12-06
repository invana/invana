import { expect, type Locator, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";
import { ensureUser, signIn } from "./users";

/** The Current password a username or email change asks for; the Password section has its own, with no help text. */
const identityPassword = (settings: Locator) =>
	settings.getByRole("textbox", {
		name: "Current password",
		description: "Needed to change your username or email.",
	});

test("a user renames themselves, creates an API key, makes it act as an agent, then revokes it from Profile", async ({
	page,
}) => {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();

	await expect(page).not.toHaveURL(/sign-in/);
	await page.goto("/?settings=profile");
	const settings = page.getByRole("dialog", { name: "Settings" });

	const name = settings.getByLabel("Display name");
	const original = E2E_USER; // display name defaults to the username
	const renamed = `Profile Spec ${Date.now()}`;
	await name.fill(renamed);
	await settings.getByRole("button", { name: "Save" }).click();
	await expect(settings.getByText(renamed, { exact: true })).toBeVisible();
	await name.fill(original);
	await settings.getByRole("button", { name: "Save" }).click();
	await expect(
		settings.getByText(original, { exact: true }).first(),
	).toBeVisible();

	await settings.getByLabel("Key name").fill("profile-spec");
	await settings.getByRole("button", { name: "Create a key" }).click();
	await expect(settings.getByText("won't be shown again")).toBeVisible();
	await expect(settings.getByText(/\/mcp$/)).toBeVisible();
	const actsAs = settings.getByRole("combobox", {
		name: "profile-spec acts as",
	});
	await expect(actsAs).toHaveText("No agent");
	await actsAs.click();
	await page.getByRole("option", { name: "Explore", exact: true }).click();
	await expect(actsAs).toHaveText("Explore");
	await settings.getByRole("button", { name: "Revoke profile-spec" }).click();
	await settings
		.getByRole("region", { name: "Revoke profile-spec?" })
		.getByRole("button", { name: "Revoke", exact: true })
		.click();
	await expect(
		settings.getByRole("button", { name: "Revoke profile-spec" }),
	).toBeHidden();

	await settings.getByRole("button", { name: "Deactivate my account" }).click();
	const confirm = settings.getByRole("button", { name: "Deactivate account" });
	await expect(confirm).toBeDisabled();
});

test("a user changes their email with the current password, and a wrong one is refused", async ({
	page,
}) => {
	const username = "e2e-profile";
	await ensureUser(username);
	await signIn(page, username);
	await page.goto("/?settings=profile");
	const settings = page.getByRole("dialog", { name: "Settings" });

	const email = settings.getByLabel("Email", { exact: true });
	await email.fill(`${username}-new@example.com`);
	await identityPassword(settings).fill("not-the-password");
	await settings.getByRole("button", { name: "Save" }).click();
	await expect(
		settings.getByText("The current password is wrong."),
	).toBeVisible();

	await identityPassword(settings).fill(E2E_PASSWORD);
	await settings.getByRole("button", { name: "Save" }).click();
	await expect(
		settings.getByText(`@${username} · ${username}-new@example.com`),
	).toBeVisible();

	// put it back, so the next run starts the same
	await email.fill(`${username}@example.com`);
	await identityPassword(settings).fill(E2E_PASSWORD);
	await settings.getByRole("button", { name: "Save" }).click();
	await expect(
		settings.getByText(`@${username} · ${username}@example.com`),
	).toBeVisible();
});

test("a new username is shown before it is saved, and can be cancelled", async ({
	page,
}) => {
	const username = "e2e-profile";
	await ensureUser(username);
	await signIn(page, username);
	await page.goto("/?settings=profile");
	const settings = page.getByRole("dialog", { name: "Settings" });

	await settings.getByLabel("Username").fill(`${username}-renamed`);
	await identityPassword(settings).fill(E2E_PASSWORD);
	await settings.getByRole("button", { name: "Save" }).click();
	await expect(
		settings.getByText(`Change your username to ${username}-renamed?`),
	).toBeVisible();
	await settings.getByRole("button", { name: "Cancel" }).click();
	await expect(
		settings.getByText(`Change your username to ${username}-renamed?`),
	).toBeHidden();
	await expect(settings.getByText(`@${username} ·`)).toBeVisible();
});
