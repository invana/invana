/**
 * Make sure the `e2e` analyst and the `e2e-admin` admin exist with their role
 * and a known password, through the engine's own CLI; with `e2e-fresh` (a placeless admin the Home specs create themselves) they are the only users the specs add
 * to the dev database. Then load two people into the throwaway test Neo4j
 * (`docker compose --profile test up -d`) for the connections spec, a table
 * into the throwaway test Postgres for the datasets spec, and start
 * the engine's test MCP server on port 8199 for the tools spec; the engine must
 * allow loopback (`INVANA_EGRESS_ALLOW=127.0.0.1`) to reach it.
 */
import { execFileSync, spawn } from "node:child_process";
import { E2E_ADMIN, E2E_PASSWORD, E2E_USER } from "./account";

const engine = new URL("../../../../engine", import.meta.url).pathname;
const repo = new URL("../../../../", import.meta.url).pathname;

const invana = (...args: string[]) =>
	execFileSync("uv", ["run", "invana", ...args], {
		cwd: engine,
		stdio: "pipe",
	});

function ensureUser(username: string, role: "analyst" | "admin") {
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

/** Its own database `e2e` in `postgres-test`, so the engine tests' `datasets` database holds only theirs. */
function seedTestDatabase() {
	const psql = (database: string, sql: string) =>
		execFileSync(
			"docker",
			[
				"compose",
				"exec",
				"-T",
				"postgres-test",
				"psql",
				"-U",
				"postgres",
				"-d",
				database,
				"-Atc",
				sql,
			],
			{ cwd: repo, stdio: "pipe" },
		).toString();
	if (!psql("postgres", "SELECT 1 FROM pg_database WHERE datname = 'e2e'"))
		psql("postgres", "CREATE DATABASE e2e");
	psql(
		"e2e",
		"DROP TABLE IF EXISTS public.e2e_people; CREATE TABLE public.e2e_people (name text); INSERT INTO public.e2e_people VALUES ('Ada'), ('Grace');",
	);
}

/** A bucket in `s3-test` with one CSV file, made with the engine's own boto3. */
function seedTestStore() {
	const seed = [
		"import boto3",
		"s3 = boto3.client('s3', endpoint_url='http://localhost:9002', aws_access_key_id='invana-test', aws_secret_access_key='testpassword', region_name='us-east-1')",
		"names = [b['Name'] for b in s3.list_buckets()['Buckets']]",
		"'e2e-files' in names or s3.create_bucket(Bucket='e2e-files')",
		"s3.put_object(Bucket='e2e-files', Key='people.csv', Body=b'name\\nAda\\nGrace\\n')",
	].join("\n");
	execFileSync("uv", ["run", "python", "-c", seed], {
		cwd: engine,
		stdio: "pipe",
	});
}

/** The test MCP server; returns a function that stops it. */
function startMcpServer(): () => void {
	const server = spawn(
		"uv",
		["run", "python", "-m", "tests.mcp_server", "8199"],
		{
			cwd: engine,
			stdio: "ignore",
		},
	);
	return () => server.kill();
}

export default function globalSetup() {
	ensureUser(E2E_USER, "analyst");
	ensureUser(E2E_ADMIN, "admin");
	seedTestGraph();
	seedTestDatabase();
	seedTestStore();
	return startMcpServer();
}
