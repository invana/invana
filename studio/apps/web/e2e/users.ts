/** Shared by the Home specs: the placeless user and the sign-in form. */
import { execFileSync } from "node:child_process";
import type { Page } from "@playwright/test";
import { E2E_PASSWORD } from "./account";

const engine = new URL("../../../../engine", import.meta.url).pathname;
const API = "http://localhost:8200";
const STARTING_PASSWORD = "e2e-starting-password-not-secret";

/** The engine CLI, run from the engine package. */
const invana = (...args: string[]) =>
	execFileSync("uv", ["run", "invana", ...args], {
		cwd: engine,
		stdio: "pipe",
	});

export async function signIn(page: Page, username: string) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(username);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: username }).waitFor();
}

/**
 * Creates a user (a platform admin when asked), or resets an existing one, with the known password; kept between runs, as users have no delete.
 * The operator's command gives a starting password and the person must choose their own, so this signs in with it and does.
 */
export async function ensureUser(
	username: string,
	{ admin = false }: { admin?: boolean } = {},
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
			STARTING_PASSWORD,
			...(admin ? ["--admin"] : []),
		);
	} catch {
		invana(
			"users",
			"set-password",
			"--username",
			username,
			"--password",
			STARTING_PASSWORD,
		);
		if (admin) invana("users", "set-admin", "--username", username, "--on");
	}
	const headers = { "content-type": "application/json" };
	const login = await fetch(`${API}/api/auth/login`, {
		method: "POST",
		headers,
		body: JSON.stringify({ username, password: STARTING_PASSWORD }),
	});
	const { access_token } = (await login.json()) as { access_token: string };
	await fetch(`${API}/api/auth/password`, {
		method: "POST",
		headers: { ...headers, authorization: `Bearer ${access_token}` },
		body: JSON.stringify({
			current_password: STARTING_PASSWORD,
			new_password: E2E_PASSWORD,
		}),
	});
}

/**
 * Creates a user, or resets an existing one, left with the starting password and no change made, so signing in
 * meets the Welcome wizard. Returns the starting password.
 */
export function startingUser(username: string) {
	try {
		invana(
			"users",
			"create",
			"--username",
			username,
			"--email",
			`${username}@example.com`,
			"--password",
			STARTING_PASSWORD,
		);
	} catch {
		invana(
			"users",
			"set-password",
			"--username",
			username,
			"--password",
			STARTING_PASSWORD,
		);
	}
	return STARTING_PASSWORD;
}
