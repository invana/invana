/**
 * Upload from a connection's dataset: a person opens Loads › Upload, picks a
 * PostgreSQL connection and one of its tables, picks the type it goes into,
 * sees the columns map by name, previews and writes, and lands on the load.
 * The disabled state for a person with no connection that serves datasets is
 * not covered: every user owns the bundled `invana-storage` (category `files`),
 * which counts as serving datasets, so no user reaches it without deleting that.
 *
 * The load goes into a throwaway Graph over the test Neo4j, so the shared airways history stays empty. The table lives in the test Postgres (`invana-postgres-test`, port 5433) and
 * the codes it holds are new to the airways data. Afterwards the load is undone,
 * the connection deleted and the table dropped.
 */
import { execFileSync } from "node:child_process";
import {
	type APIRequestContext,
	type APIResponse,
	expect,
	type Page,
	request,
	test,
} from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";
import { signIn } from "./users";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const SHOTS = process.env.E2E_SHOTS;
const RUN = Date.now();
const CONNECTION = `e2e-upload-sql-${RUN}`;
const GRAPH = `e2e-upload-${RUN}`;
const MODEL = "Air";
const TYPE = "Airport";
const TABLE = "public.e2e_airports";

let api: APIRequestContext;
let connectionId = "";
let loadId = "";
let graphConnectionId = "";

async function ok(response: Promise<APIResponse>) {
	const r = await response;
	expect(r.ok(), `${r.url()} → ${r.status()} ${await r.text()}`).toBe(true);
	return r.status() === 204 ? null : r.json();
}

async function as(username: string) {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await anon.post("/api/auth/login", {
		data: { username, password: E2E_PASSWORD },
	});
	const { access_token } = await login.json();
	await anon.dispose();
	return request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${access_token}` },
	});
}

const sql = (statement: string) =>
	execFileSync(
		"docker",
		[
			"exec",
			"invana-postgres-test",
			"psql",
			"-U",
			"postgres",
			"-d",
			"e2e",
			"-c",
			statement,
		],
		{ stdio: "pipe" },
	);

async function opensUpload(page: Page, url: string) {
	await signIn(page, E2E_USER);
	await page.goto(url);
}

test.beforeAll(async () => {
	api = await as(E2E_USER);
	sql(`DROP TABLE IF EXISTS ${TABLE}`);
	sql(`CREATE TABLE ${TABLE} (code text, "desc" text)`);
	sql(
		`INSERT INTO ${TABLE} VALUES ('ZZA', 'Zed A Airport'), ('ZZB', 'Zed B Airport')`,
	);
	const connection = await ok(
		api.post("/api/connections", {
			data: {
				name: CONNECTION,
				kind: "postgres",
				config: {
					host: "localhost",
					port: 5433,
					database: "e2e",
					password: "testpassword",
					ssl: "disable",
				},
			},
		}),
	);
	connectionId = connection.id;
	const graphConnection = await ok(
		api.post("/api/connections", {
			data: {
				name: GRAPH,
				kind: "neo4j",
				config: { uri: "bolt://localhost:7688", password: "testpassword" },
			},
		}),
	);
	graphConnectionId = graphConnection.id;
	await ok(
		api.post("/api/graphs", {
			data: { name: GRAPH, connection_id: graphConnectionId },
		}),
	);
	const models = `/api/graphs/${GRAPH}/models`;
	await ok(api.post(models, { data: { name: MODEL } }));
	await ok(
		api.post(`${models}/${MODEL}/draft/node-types`, {
			data: {
				name: TYPE,
				label: `E2EUpload${RUN}`,
				properties: [{ name: "code", key: true }, { name: "desc" }],
			},
		}),
	);
	await ok(api.post(`${models}/${MODEL}/publish`, { data: { note: "e2e" } }));
});

test.afterAll(async () => {
	if (loadId) {
		const loads = `/api/graphs/${GRAPH}/loads`;
		const undo = await ok(api.post(`${loads}/${loadId}/undo`));
		await expect
			.poll(async () => (await ok(api.get(`${loads}/${undo.id}`))).state)
			.not.toBe("running");
	}
	// Publish a version without the type, so its constraint leaves the test Neo4j too.
	const model = `/api/graphs/${GRAPH}/models/${MODEL}`;
	await ok(api.post(`${model}/draft`));
	const draft = await (await api.get(model)).json();
	for (const t of draft.draft_version.node_types)
		await ok(api.delete(`${model}/draft/node-types/${t.key}`));
	await ok(
		api.post(`${model}/publish`, {
			data: { note: "e2e", drop_undeclared: true },
		}),
	);
	await ok(api.delete(`/api/graphs/${GRAPH}`));
	await api.delete(`/api/connections/${graphConnectionId}`);
	await api.delete(`/api/connections/${connectionId}`);
	sql(`DROP TABLE IF EXISTS ${TABLE}`);
	await api.dispose();
});

test("a person loads a table of a connection into a type, previews and writes it", async ({
	page,
}) => {
	await opensUpload(page, `/g/${GRAPH}/model/loads`);
	await page.getByRole("button", { name: "Upload", exact: true }).click();
	const upload = page.getByRole("dialog");

	await upload.getByRole("radio", { name: /A connection's dataset/ }).click();
	await upload.getByRole("combobox", { name: "Connection" }).click();
	await page.getByRole("option", { name: new RegExp(CONNECTION) }).click();
	await upload.getByRole("combobox", { name: "Dataset" }).click();
	await page.getByRole("option", { name: /public\.e2e_airports/ }).click();
	await expect(
		page.getByRole("option", { name: /public\.e2e_airports/ }),
	).toBeHidden();
	await expect(upload).toContainText(`${CONNECTION} · public.e2e_airports`);
	if (SHOTS) await page.screenshot({ path: `${SHOTS}/source-step.png` });
	await upload.getByRole("button", { name: "Next", exact: true }).click();

	await upload.getByRole("combobox", { name: "Model" }).click();
	await page.getByRole("option", { name: MODEL, exact: true }).click();
	await upload.getByRole("combobox", { name: "Type" }).click();
	await page.getByRole("option", { name: TYPE, exact: true }).click();
	await upload.getByRole("button", { name: "Next", exact: true }).click();

	await expect(
		upload.getByRole("columnheader", { name: "Column in the dataset" }),
	).toBeVisible();
	await expect(
		upload.getByRole("cell", { name: "code", exact: true }),
	).toBeVisible();
	await expect(
		upload.getByRole("cell", { name: "desc", exact: true }),
	).toBeVisible();
	await expect(
		upload.getByRole("combobox", { name: "Property for code" }),
	).toContainText("code");
	await expect(
		upload.getByRole("combobox", { name: "Property for desc" }),
	).toContainText("desc");
	if (SHOTS) await page.screenshot({ path: `${SHOTS}/columns-step.png` });

	await upload.getByRole("button", { name: "Preview", exact: true }).click();
	await expect(upload.getByText("To create")).toBeVisible();
	await upload.getByRole("button", { name: "Write 2 records" }).click();

	await expect(page).toHaveURL(new RegExp(`/g/${GRAPH}/model/loads/[^/]+$`));
	loadId = page.url().split("/").pop() ?? "";
	await expect(page.getByText("Written").first()).toBeVisible();
	await expect(page.getByRole("heading", { level: 1 })).toContainText(
		`${CONNECTION} · public.e2e_airports`,
	);
	await expect(page.getByText("2 new · 0 updated")).toBeVisible();
	await expect(page.getByRole("tab", { name: /Changes · 4/ })).toBeVisible();
	await expect(page.getByRole("tab", { name: /Refused · 0/ })).toBeVisible();
});

test("the dataset source opens from ?open=dataset", async ({ page }) => {
	await opensUpload(page, `/g/${GRAPH}/model/loads?open=dataset`);
	const upload = page.getByRole("dialog");
	await expect(
		upload.getByRole("radio", { name: /A connection's dataset/ }),
	).toBeChecked();
	await expect(
		upload.getByRole("combobox", { name: "Connection" }),
	).toBeVisible();
	await upload.getByRole("button", { name: "Close" }).click();
});
