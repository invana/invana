/**
 * Make sure the `e2e` user exists with a known password, through the engine's
 * own CLI. It is the only thing the specs write to the dev database.
 */
import { execFileSync } from "node:child_process";
import { E2E_PASSWORD, E2E_USER } from "./account";

const engine = new URL("../../../../engine", import.meta.url).pathname;

const invana = (...args: string[]) =>
	execFileSync("uv", ["run", "invana", ...args], {
		cwd: engine,
		stdio: "pipe",
	});

export default function globalSetup() {
	try {
		invana(
			"users",
			"create",
			"--username",
			E2E_USER,
			"--email",
			`${E2E_USER}@example.com`,
			"--password",
			E2E_PASSWORD,
		);
	} catch {
		invana(
			"users",
			"set-password",
			"--username",
			E2E_USER,
			"--password",
			E2E_PASSWORD,
		);
	}
}
