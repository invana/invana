/**
 * The Model product on a throwaway Graph over the test Neo4j
 * (`docker compose --profile test up -d`): its owner edits a property into the
 * draft and publishes it, which creates its index and constraint in Neo4j; another
 * person cannot see it; a constraint dropped by hand
 * shows on the Database page and Repair brings it back. The Graph, its
 * connection and the database indexes are removed afterwards.
 */
import { execFileSync } from "node:child_process";
import {
	type APIRequestContext,
	expect,
	type Page,
	request,
	test,
} from "@playwright/test";
import { E2E_OTHER, E2E_PASSWORD, E2E_USER } from "./account";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const RUN = Date.now();
const GRAPH = `e2e-model-${RUN}`;
const MODEL = "Fleet";
const LABEL = "E2EAircraft";

let api: APIRequestContext;
let connectionId = "";

async function asOwner(): Promise<APIRequestContext> {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await anon.post("/api/auth/login", {
		data: { username: E2E_USER, password: E2E_PASSWORD },
	});
	expect(login.ok()).toBe(true);
	const { access_token } = await login.json();
	await anon.dispose();
	return request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${access_token}` },
	});
}

async function ok(response: Promise<import("@playwright/test").APIResponse>) {
	const r = await response;
	expect(r.ok(), `${r.url()} → ${r.status()} ${await r.text()}`).toBe(true);
	return r.status() === 204 ? null : r.json();
}

async function signIn(page: Page, username: string) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(username);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: username }).waitFor();
}

test.beforeAll(async () => {
	api = await asOwner();
	const connection = await ok(
		api.post("/api/connections", {
			data: {
				name: GRAPH,
				kind: "neo4j",
				config: { uri: "bolt://localhost:7688", password: "testpassword" },
			},
		}),
	);
	connectionId = connection.id;
	await ok(
		api.post("/api/graphs", {
			data: { name: GRAPH, connection_id: connectionId },
		}),
	);
	const models = `/api/graphs/${GRAPH}/models`;
	await ok(api.post(models, { data: { name: MODEL } }));
	await ok(
		api.post(`${models}/${MODEL}/draft/node-types`, {
			data: {
				name: "Aircraft",
				label: LABEL,
				properties: [
					{ name: "tail", key: true, required: true },
					{ name: "model" },
				],
			},
		}),
	);
});

test.afterAll(async () => {
	const model = `/api/graphs/${GRAPH}/models/${MODEL}`;
	const m = await (await api.get(model)).json();
	if (m.active) {
		// Publish a version without the type, so its indexes leave the test Neo4j too.
		if (!m.draft) await ok(api.post(`${model}/draft`));
		const draft = await (await api.get(model)).json();
		for (const t of draft.draft_version.node_types)
			await ok(api.delete(`${model}/draft/node-types/${t.key}`));
		await ok(
			api.post(`${model}/publish`, {
				data: { note: "e2e", drop_undeclared: true },
			}),
		);
	}
	await ok(api.delete(`/api/graphs/${GRAPH}`));
	await ok(api.delete(`/api/connections/${connectionId}`));
	await api.dispose();
});

test("a type in a draft becomes abstract as its switch is flipped, and stays so", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto(`/g/${GRAPH}/model`);
	await page.getByRole("link", { name: MODEL }).click();
	await page.getByRole("tab", { name: "Types" }).click();
	await page
		.getByRole("table")
		.first()
		.getByRole("link", { name: "Aircraft", exact: true })
		.click();
	await expect(page.getByText(`Editing ${MODEL} v1 draft`)).toBeVisible();

	// Abstract applies the moment it is flipped, and is still on after a reload.
	const abstract = page.getByRole("switch", { name: "Abstract" });
	await abstract.click();
	await expect(abstract).toBeChecked();
	await page.reload();
	await expect(page.getByRole("switch", { name: "Abstract" })).toBeChecked();
	await page.getByRole("switch", { name: "Abstract" }).click();
	await expect(
		page.getByRole("switch", { name: "Abstract" }),
	).not.toBeChecked();
});

test("its owner edits a property into the draft and publishes it", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto(`/g/${GRAPH}/model`);

	await page.getByText(/^Detail:/).click();
	await page.getByText(/^High/).click();
	await expect(page.getByText(/^Detail: High/)).toBeVisible();

	await page.getByRole("link", { name: MODEL }).click();
	await page.getByRole("tab", { name: "Types" }).click();
	// The tree column links the type too; open it from the Types table.
	await page
		.getByRole("table")
		.first()
		.getByRole("link", { name: "Aircraft", exact: true })
		.click();
	await expect(page.getByText(`Editing ${MODEL} v1 draft`)).toBeVisible();

	await page.getByRole("button", { name: "Edit model" }).click();
	const editor = page.getByRole("dialog");
	await editor.getByLabel("Index").click();
	await page.getByRole("option", { name: "range" }).click();
	await editor.getByRole("button", { name: "Save to draft" }).click();
	await expect(editor).toHaveCount(0);
	const row = page.getByRole("row", { name: /^model/ });
	await expect(row.getByRole("cell", { name: "range" })).toBeVisible();

	await page.getByRole("button", { name: "Review and publish" }).click();
	const publish = page.getByRole("dialog");
	await expect(publish.getByText(/Database changes · [1-9]/)).toBeVisible();
	await publish.getByLabel(/Why this version/).fill("e2e: first version");
	await publish.getByRole("button", { name: "Publish v1" }).click();
	await expect(publish).toHaveCount(0);
	await expect(page.getByText(`Editing ${MODEL} v1 draft`)).toHaveCount(0);
});

const AVIATION = `@prefix : <https://example.org/aviation#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
<https://example.org/aviation> a owl:Ontology ; rdfs:label "Aviation" .
:Organization a owl:Class .
:Airline a owl:Class ; rdfs:subClassOf :Organization ; owl:hasKey ( :iata ) .
:Airport a owl:Class ; owl:hasKey ( :code ) .
:Spaceport a owl:Class .
:name a owl:DatatypeProperty ; rdfs:domain :Organization ; rdfs:range xsd:string .
:iata a owl:DatatypeProperty ; rdfs:domain :Airline ; rdfs:range xsd:string .
:code a owl:DatatypeProperty ; rdfs:domain :Airport ; rdfs:range xsd:string .
:hubAt a owl:ObjectProperty ; rdfs:domain :Airline ; rdfs:range :Airport .
`;

test("a model comes in from an OWL file, its subtype inherits, and it goes out as OWL", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto(`/g/${GRAPH}/model`);
	await page.getByRole("button", { name: "New model" }).first().click();
	const dialog = page.getByRole("dialog");
	await dialog.getByRole("radio", { name: "A file" }).click();
	await dialog.getByLabel("File").setInputFiles({
		name: "aviation.ttl",
		mimeType: "text/turtle",
		buffer: Buffer.from(AVIATION),
	});
	await expect(dialog.getByText("0 picked of 4 classes")).toBeVisible();
	await dialog.getByLabel("Airline").check();
	await dialog.getByRole("button", { name: "Preview the draft" }).click();
	// Airline brings its parent and the class its hubAt points at; Spaceport stays out.
	await expect(dialog.getByText(/^3 node types · 1 edge types/)).toBeVisible();
	await dialog.getByRole("button", { name: "Create draft" }).click();
	await expect(page).toHaveURL(/\/models\/Aviation/);

	await page.getByRole("button", { name: "Export" }).click();
	await page.getByRole("menuitem", { name: /^OWL/ }).hover();
	const download = page.waitForEvent("download");
	await page.getByRole("menuitem", { name: "Turtle" }).click();
	expect((await download).suggestedFilename()).toBe("Aviation-v1.ttl");

	await page.getByRole("tab", { name: "Types" }).click();
	await page
		.getByRole("table")
		.first()
		.getByRole("link", { name: "Airline", exact: true })
		.click();
	await expect(page.getByLabel("Extends")).toHaveText("Organization");
	const inherited = page.getByRole("region", { name: /^Inherited/ });
	await expect(
		inherited.getByRole("row", { name: /^name string name/ }),
	).toBeVisible();
});

test("another person cannot see the Graph or its model", async () => {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await anon.post("/api/auth/login", {
		data: { username: E2E_OTHER, password: E2E_PASSWORD },
	});
	const { access_token } = await login.json();
	const other = await request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${access_token}` },
	});
	expect((await other.get(`/api/graphs/${GRAPH}`)).status()).toBe(404);
	expect(
		(await other.get(`/api/graphs/${GRAPH}/models/${MODEL}`)).status(),
	).toBe(404);
	const listed = await (await other.get("/api/graphs")).json();
	expect(listed.map((g: { name: string }) => g.name)).not.toContain(GRAPH);
	await Promise.all([anon.dispose(), other.dispose()]);
});

test("a constraint dropped by hand shows as drift and Repair brings it back", async ({
	page,
}) => {
	const model = `/api/graphs/${GRAPH}/models/${MODEL}`;
	if (!(await ok(api.get(model))).active)
		await ok(api.post(`${model}/publish`, { data: { note: "e2e" } }));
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
			"DROP CONSTRAINT invana_e2eaircraft_tail_unique IF EXISTS",
		],
		{ cwd: new URL("../../../../", import.meta.url).pathname, stdio: "pipe" },
	);

	await signIn(page, E2E_USER);
	await page.goto(`/g/${GRAPH}/model/database`);
	const missing = page.getByRole("row", { name: /index missing/ });
	await expect(missing).toContainText("Aircraft.tail");
	await page.getByRole("button", { name: `Repair ${MODEL} · 1` }).click();
	await expect(missing).toHaveCount(0);
});
