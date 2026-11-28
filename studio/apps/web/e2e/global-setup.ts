/**
 * Make sure the `e2e` user and a second person, `e2e-other`, exist with a known password, through the engine's own CLI; with `e2e-fresh` (a placeless user the Home specs create themselves) they are the only users the specs add
 * to the dev database. Then load two people into the throwaway test Neo4j
 * (`docker compose --profile test up -d`) for the connections spec, a table
 * into the throwaway test Postgres for the datasets spec, and start
 * the engine's test MCP server on port 8199 for the tools spec; the engine must
 * allow loopback (`INVANA_EGRESS_ALLOW=127.0.0.1`) to reach it.
 */
import { execFileSync, spawn } from "node:child_process";
import { E2E_ADMIN, E2E_OTHER, E2E_USER } from "./account";
import { ensureAirways } from "./airways";
import { ensureUser } from "./users";

const engine = new URL("../../../../engine", import.meta.url).pathname;
const repo = new URL("../../../../", import.meta.url).pathname;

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

export default async function globalSetup() {
	await ensureUser(E2E_USER);
	await ensureUser(E2E_OTHER);
	await ensureUser(E2E_ADMIN, { admin: true });
	await ensureAirways();
	seedTestGraph();
	seedTestDatabase();
	seedTestStore();
	return startMcpServer();
}
