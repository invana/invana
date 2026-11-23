/**
 * Make sure the `e2e` member and the `e2e-admin` admin exist with a known
 * password, through the engine's own CLI; they are the only users the specs add
 * to the dev database. Then load two people into the throwaway test Neo4j
 * (`docker compose --profile test up -d`) for the connections spec.
 */
import { execFileSync } from "node:child_process";
import { E2E_ADMIN, E2E_PASSWORD, E2E_USER } from "./account";

const engine = new URL("../../../../engine", import.meta.url).pathname;
const repo = new URL("../../../../", import.meta.url).pathname;

const invana = (...args: string[]) =>
	execFileSync("uv", ["run", "invana", ...args], {
		cwd: engine,
		stdio: "pipe",
	});

function ensureUser(username: string, admin: boolean) {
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
			...(admin ? ["--admin"] : []),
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
	}
}

function seedTestGraph() {
	execFileSync(
		"docker",
		[
			"compose",
			"exec",
			"-T",
			"neo4j-test",
			"cypher-shell",
			"-u",
			"neo4j",
			"-p",
			"testpassword",
			"MATCH (n) DETACH DELETE n; CREATE (:Person {name: 'Ada'})-[:KNOWS]->(:Person {name: 'Grace'});",
		],
		{ cwd: repo, stdio: "pipe" },
	);
}

export default function globalSetup() {
	ensureUser(E2E_USER, false);
	ensureUser(E2E_ADMIN, true);
	seedTestGraph();
}
