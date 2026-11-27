/**
 * New Graph over a graph database: the engine refuses a Graph over any other
 * kind of connection, the modal offers free graph databases only, a modeller
 * creates a Graph and lands on its Global model, an analyst cannot, and a new
 * admin connects a database from Home and returns to the modal with it chosen.
 * Every connection and Graph the specs make is deleted afterwards; the
 * connections point at the throwaway test Neo4j and are never read or written.
 */
import {
	type APIRequestContext,
	expect,
	type Page,
	request,
	test,
} from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD, E2E_USER } from "./account";
import { ensureUser, signIn } from "./users";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const MODELLER = "e2e-modeller";
const NEW_ADMIN = "e2e-newgraph";
const NEO4J = { uri: "bolt://localhost:7688", password: "testpassword" };

async function login(username: string): Promise<APIRequestContext> {
	const anon = await request.newContext({ baseURL: ENGINE });
	const res = await anon.post("/api/auth/login", {
		data: { username, password: E2E_PASSWORD },
	});
	expect(res.ok(), `login ${username} → ${res.status()}`).toBe(true);
	const { access_token } = await res.json();
	await anon.dispose();
	return request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${access_token}` },
	});
}

let admin: APIRequestContext;
const connections: string[] = [];
const graphs: string[] = [];
const stamp = Date.now();

async function connect(
	name: string,
	kind: string,
	config: Record<string, unknown>,
): Promise<string> {
	const res = await admin.post("/api/connections", {
		data: { name, kind, config },
	});
	expect(res.status(), await res.text()).toBe(201);
	const { id } = await res.json();
	connections.push(id);
	return id;
}

test.beforeAll(async () => {
	ensureUser(MODELLER, "modeller");
	ensureUser(NEW_ADMIN, "admin");
	admin = await login(E2E_ADMIN);
});

test.afterAll(async () => {
	for (const name of graphs) await admin.delete(`/api/graphs/${name}`);
	for (const id of connections) await admin.delete(`/api/connections/${id}`);
	await admin.dispose();
});

const newGraphDialog = (page: Page) =>
	page.getByRole("dialog", { name: "New Graph" });

test("a connection that is not a graph database is refused and not listed", async ({
	page,
}) => {
	const other = await connect(`e2e-ollama-${stamp}`, "ollama", {
		url: "http://localhost:11434",
	});
	const refused = await admin.post("/api/graphs", {
		data: { name: `e2e-refused-${stamp}`, connection_id: other },
	});
	expect(refused.status()).toBe(422);
	expect((await refused.json()).code).toBe("graph.not_graph_database");

	const listed = await admin.get("/api/connections?category=graph-database");
	expect(listed.ok()).toBe(true);
	expect((await listed.json()).map((c: { id: string }) => c.id)).not.toContain(
		other,
	);

	// and the modal does not offer it
	await signIn(page, MODELLER);
	await page.goto("/?new-graph");
	const dialog = newGraphDialog(page);
	await expect(
		dialog.getByRole("button", { name: "Create Graph" }),
	).toBeVisible();
	await expect(dialog.getByText(`e2e-ollama-${stamp}`)).toHaveCount(0);
});

test("a modeller creates a Graph over a free graph database and lands on its Global model", async ({
	page,
}) => {
	const name = `e2e-ng-${stamp}`;
	const db = `e2e-neo4j-${stamp}`;
	await connect(db, "neo4j", NEO4J);
	graphs.push(name);

	await signIn(page, MODELLER);
	await page.goto("/");
	await page.getByRole("button", { name: /^New Graph/ }).click();
	const dialog = newGraphDialog(page);
	await dialog.getByLabel("Name").fill(name);
	await dialog.getByRole("radio", { name: new RegExp(db) }).check();
	await dialog.getByRole("button", { name: "Create Graph" }).click();
	await expect(page).toHaveURL(new RegExp(`/g/${name}/model`));
	await expect(newGraphDialog(page)).toHaveCount(0);
});

test("an analyst sees New Graph disabled with its reason and gets 403 from the engine", async ({
	page,
}) => {
	const analyst = await login(E2E_USER);
	const connection = {
		id: await connect(`e2e-neo4j-analyst-${stamp}`, "neo4j", NEO4J),
	};
	const res = await analyst.post("/api/graphs", {
		data: { name: `e2e-denied-${stamp}`, connection_id: connection.id },
	});
	expect(res.status()).toBe(403);
	await analyst.dispose();

	await signIn(page, E2E_USER);
	await page.goto("/");
	const button = page
		.locator("section")
		.filter({ has: page.getByRole("heading", { name: "Your Graphs" }) })
		.getByRole("button", { name: "New Graph" });
	await expect(button).toBeDisabled();
	await expect(button).toHaveAttribute(
		"title",
		"Ask a modeller or an admin to create a Graph",
	);
});

test("a new admin adds a database for New Graph and returns to New Graph with it chosen", async ({
	page,
}) => {
	const name = `e2e-ng-admin-${stamp}`;
	const db = `e2e-neo4j-ui-${stamp}`;
	graphs.push(name);

	await signIn(page, NEW_ADMIN);
	// What New Graph's "Add a database" opens: Settings › Add a connection, for New Graph.
	await page.goto("/?for=new-graph&settings=connections/new");

	const settings = page.getByRole("dialog", { name: "Settings" });
	await expect(settings.getByText("Graph databases").first()).toBeVisible();
	await expect(settings.getByRole("button", { name: /^Neo4j/ })).toBeVisible();
	await expect(
		settings.getByRole("button", { name: /^Postgres/i }),
	).toHaveCount(0);
	await expect(settings.getByRole("button", { name: /^Ollama/ })).toHaveCount(
		0,
	);

	await settings.getByRole("button", { name: /^Neo4j/ }).click();
	await settings.getByLabel("Name", { exact: true }).fill(db);
	await settings.getByLabel("URI").fill(NEO4J.uri);
	await settings.getByLabel("Password", { exact: true }).fill(NEO4J.password);
	await settings.getByRole("button", { name: "Save" }).click();

	const dialog = newGraphDialog(page);
	await expect(dialog).toBeVisible();
	await expect(
		dialog.getByRole("radio", { name: new RegExp(db) }),
	).toBeChecked();
	await dialog.getByLabel("Name").fill(name);
	await dialog.getByRole("button", { name: "Create Graph" }).click();
	await expect(page).toHaveURL(new RegExp(`/g/${name}/model`));

	// remove the connection the form made
	const made = await (await admin.get("/api/connections")).json();
	const mine = made.find((c: { name: string }) => c.name === db);
	if (mine) connections.push(mine.id);
});
