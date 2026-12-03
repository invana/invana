import { execFileSync } from "node:child_process";

const repo = new URL("../../../../", import.meta.url).pathname;

/** Runs a command in a service of the e2e databases: the one place Studio's specs name that compose file. */
export function composeExec(service: string, command: string[]): string {
	return execFileSync(
		"docker",
		[
			"compose",
			"-f",
			"docker-compose.e2e.yml",
			"exec",
			"-T",
			service,
			...command,
		],
		{ cwd: repo, stdio: "pipe" },
	).toString();
}

/** A Cypher statement run in the e2e Neo4j. */
export function cypher(statement: string): string {
	return composeExec("neo4j", [
		"cypher-shell",
		"-u",
		"neo4j",
		"-p",
		"testpassword",
		statement,
	]);
}

/** A SQL statement run in a database of the e2e Postgres. */
export function psql(database: string, statement: string): string {
	return composeExec("postgres", [
		"psql",
		"-U",
		"postgres",
		"-d",
		database,
		"-Atc",
		statement,
	]);
}
