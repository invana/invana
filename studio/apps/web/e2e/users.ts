/** Shared by the Home specs: the placeless user and the sign-in form. */
import { execFileSync } from "node:child_process";
import type { Page } from "@playwright/test";
import { E2E_FRESH, E2E_PASSWORD } from "./account";

const engine = new URL("../../../../engine", import.meta.url).pathname;

/** The engine CLI, run from the engine package. */
const invana = (...args: string[]) =>
	execFileSync("uv", ["run", "invana", ...args], {
		cwd: engine,
		stdio: "pipe",
	});

/**
 * Creates the placeless user as an admin, so Home shows all three starts; kept
 * between runs, as users have no delete.
 */
export function ensureFreshUser() {
	try {
		invana(
			"users",
			"create",
			"--username",
			E2E_FRESH,
			"--email",
			`${E2E_FRESH}@example.com`,
			"--password",
			E2E_PASSWORD,
			"--role",
			"admin",
		);
	} catch {
		invana("users", "set-role", "--username", E2E_FRESH, "--role", "admin");
	}
}

export async function signIn(page: Page, username: string) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(username);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: username }).waitFor();
}

/** Creates a user with a role and a known password, or resets an existing one; kept between runs. */
export function ensureUser(
	username: string,
	role: "analyst" | "modeller" | "admin",
) {
	try {
		invana(
			"users",
			"create",
			"--username",
			username,
			"--email",
			`${username}@example.com`,
			"--password",
			E2E_PASSWORD,
			"--role",
			role,
		);
	} catch {
		invana(
			"users",
			"set-password",
			"--username",
			username,
			"--password",
			E2E_PASSWORD,
		);
		invana("users", "set-role", "--username", username, "--role", role);
	}
}
