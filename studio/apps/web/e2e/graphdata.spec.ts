/**
 * Model › Graph Data on a throwaway Graph over the test Neo4j
 * (`docker compose --profile test up -d`): a person uploads a CSV into a type
 * from its records, sees the preview with the refused row, writes it, opens
 * the load, and undoes it; then adds two records by hand, fixes one from its
 * page and sees the fix in its history, and fixes both from the picked rows;
 * then merges two picked records, keeping one value of the record removed.
 * Uploads go to the storage the dev engine has picked (the bundled
 * `invana-storage` by default); with none picked the upload test is skipped,
 * as picking one would change the dev install. Every load is undone, newest
 * first, and the Graph, its connection and the type's constraint are removed
 * afterwards.
 */
import {
	type APIRequestContext,
	expect,
	type Page,
	request,
	test,
} from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const RUN = Date.now();
const GRAPH = `e2e-data-${RUN}`;
const MODEL = "Fleet";
const TYPE = "Aircraft";
const LABEL = `E2EData${RUN}`;
const CSV = "tail,model\nG-ABCD,A320\nG-EFGH,B737\n,A321\n";

let api: APIRequestContext;
let connectionId = "";
let storage = false;

async function ok(response: Promise<import("@playwright/test").APIResponse>) {
	const r = await response;
	expect(r.ok(), `${r.url()} → ${r.status()} ${await r.text()}`).toBe(true);
	return r.status() === 204 ? null : r.json();
}

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
}

test.beforeAll(async () => {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await anon.post("/api/auth/login", {
		data: { username: E2E_USER, password: E2E_PASSWORD },
	});
	const { access_token } = await login.json();
	await anon.dispose();
	api = await request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${access_token}` },
	});
	storage = !!(await ok(api.get("/api/storage"))).connection;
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
				name: TYPE,
				label: LABEL,
				properties: [{ name: "tail", key: true }, { name: "model" }],
			},
		}),
	);
	await ok(api.post(`${models}/${MODEL}/publish`, { data: { note: "e2e" } }));
});

/** Undo every load that is not an undo, newest first, so the test Neo4j keeps no records. */
async function undoAll() {
	const loads = `/api/graphs/${GRAPH}/loads`;
	const { loads: all } = await ok(api.get(loads));
	for (const load of all) {
		if (load.how === "undo" || !["written", "partly"].includes(load.state))
			continue;
		const undo = await ok(api.post(`${loads}/${load.id}/undo`));
		await expect
			.poll(async () => (await ok(api.get(`${loads}/${undo.id}`))).state)
			.not.toBe("running");
	}
}

test.afterAll(async () => {
	await undoAll();
	const model = `/api/graphs/${GRAPH}/models/${MODEL}`;
	// Publish a version without the type, so its constraint leaves the test Neo4j too.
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
	await ok(api.delete(`/api/connections/${connectionId}`));
	await api.dispose();
});

test("a person uploads a CSV into a type, previews, writes, opens the load and undoes it", async ({
	page,
}) => {
	test.skip(
		!storage,
		"The dev engine has no storage picked: Settings › Storage.",
	);
	await signIn(page);
	await page.goto(`/g/${GRAPH}/model/records/${MODEL}/${TYPE}`);
	await expect(page.getByText(`No ${TYPE} records yet`)).toBeVisible();

	await page.getByRole("button", { name: `Load into ${TYPE}` }).click();
	const upload = page.getByRole("dialog");
	await upload.locator('input[type="file"]').setInputFiles({
		name: "aircraft.csv",
		mimeType: "text/csv",
		buffer: Buffer.from(CSV),
	});
	await expect(
		upload.getByRole("cell", { name: "tail", exact: true }),
	).toBeVisible();
	await upload.getByRole("button", { name: "Preview", exact: true }).click();
	await expect(upload.getByText("To create")).toBeVisible();
	await expect(upload.getByText(/tail is empty/)).toBeVisible();
	await upload.getByRole("button", { name: "Write 2 records" }).click();

	await expect(page).toHaveURL(new RegExp(`/g/${GRAPH}/model/loads/`));
	await expect(page.getByText("Partly written").first()).toBeVisible();
	await expect(page.getByRole("tab", { name: /Changes · 4/ })).toBeVisible();

	await page.getByRole("button", { name: "Undo load" }).click();
	const confirm = page.getByRole("alertdialog");
	await expect(confirm).toContainText("2 records are removed");
	await confirm.getByRole("button", { name: "Undo load" }).click();
	await expect(page.getByText("Undid a load of")).toBeVisible();
	await expect(page.getByText("Written").first()).toBeVisible();

	await page.goto(`/g/${GRAPH}/model/records/${MODEL}/${TYPE}`);
	await expect(page.getByText(`No ${TYPE} records yet`)).toBeVisible();
});

test("a person adds records by hand, fixes one from its page and both from the picked rows", async ({
	page,
}) => {
	await signIn(page);
	await page.goto(`/g/${GRAPH}/model/records/${MODEL}/${TYPE}`);
	await page.getByRole("button", { name: "Add by hand" }).click();
	const add = page.getByRole("dialog");
	await add.getByLabel(/^tail/).fill("G-HAND");
	await add.getByLabel(/^model/).fill("A320");
	await add.getByRole("button", { name: "Add another record" }).click();
	await add
		.getByRole("region", { name: "Record 2" })
		.getByLabel(/^tail/)
		.fill("G-PICK");
	await add.getByRole("button", { name: "Preview", exact: true }).click();
	await expect(add.getByText("To add")).toBeVisible();
	await add.getByRole("button", { name: "Add 2 records" }).click();
	await expect(page).toHaveURL(new RegExp(`/g/${GRAPH}/model/loads/`));
	await expect(page.getByText("Added by hand · 2 records")).toBeVisible();

	await page.goto(`/g/${GRAPH}/model/records/${MODEL}/${TYPE}/G-HAND`);
	await page.getByRole("button", { name: "Fix values" }).click();
	const fix = page.getByRole("dialog");
	await fix.getByLabel("New model").fill("A321neo");
	await fix.getByLabel(/Why/).fill("Re-engined");
	await fix.getByRole("button", { name: "Preview", exact: true }).click();
	await expect(fix.getByText("Records fixed")).toBeVisible();
	await fix.getByRole("button", { name: "Write 1 value" }).click();
	await expect(fix).toBeHidden();
	await page.getByRole("tab", { name: "History" }).click();
	await expect(page.getByText("model A320 → A321neo")).toBeVisible();

	await page.goto(`/g/${GRAPH}/model/records/${MODEL}/${TYPE}`);
	await page.getByRole("checkbox", { name: "Pick G-HAND" }).click();
	await page.getByRole("checkbox", { name: "Pick G-PICK" }).click();
	const bar = page.getByRole("region", { name: "Picked rows" });
	await expect(bar).toContainText("2 picked");
	await bar.getByRole("button", { name: "Fix values" }).click();
	const many = page.getByRole("dialog");
	await expect(many).toContainText(`Fix values of 2 ${TYPE} records`);
	await many.getByLabel("New model").fill("B747");
	await many.getByRole("button", { name: "Preview", exact: true }).click();
	await many.getByRole("button", { name: "Write 2 values" }).click();
	await expect(many).toBeHidden();
	await expect(page.getByRole("cell", { name: "B747" })).toHaveCount(2);
});

test("a person merges two picked records, keeping a value of the one removed", async ({
	page,
}) => {
	const records = `/api/graphs/${GRAPH}/models/${MODEL}/types/${TYPE}/records`;
	const added = await ok(
		api.post(`${records}/add`, {
			data: {
				rows: [
					{ key: "G-MRGA", values: { model: "A320" }, seen: {} },
					{ key: "G-MRGB", values: { model: "A319" }, seen: {} },
				],
			},
		}),
	);
	const loads = `/api/graphs/${GRAPH}/loads`;
	await ok(api.post(`${loads}/${added.id}/preview`));
	await ok(api.post(`${loads}/${added.id}/run`));
	await expect
		.poll(async () => (await ok(api.get(`${loads}/${added.id}`))).state)
		.toBe("written");

	await signIn(page);
	await page.goto(`/g/${GRAPH}/model/records/${MODEL}/${TYPE}`);
	await page.getByRole("checkbox", { name: "Pick G-MRGA" }).click();
	await page.getByRole("checkbox", { name: "Pick G-MRGB" }).click();
	await page
		.getByRole("region", { name: "Picked rows" })
		.getByRole("button", { name: "Merge" })
		.click();
	const merge = page.getByRole("dialog");
	await expect(merge).toContainText("Merge G-MRGB into G-MRGA");
	await merge.getByRole("radio", { name: "A319" }).click();
	await merge.getByRole("button", { name: "Preview", exact: true }).click();
	await expect(merge.getByText("Records merged")).toBeVisible();
	await merge
		.getByRole("button", { name: "Merge 1 record into G-MRGA" })
		.click();

	await expect(page).toHaveURL(new RegExp(`/g/${GRAPH}/model/loads/`));
	await expect(
		page.getByRole("heading", { name: "Merged G-MRGB into G-MRGA" }),
	).toBeVisible();
	await page.goto(`/g/${GRAPH}/model/records/${MODEL}/${TYPE}/G-MRGA`);
	await expect(page.getByRole("cell", { name: "A319" })).toBeVisible();
	await page.goto(`/g/${GRAPH}/model/records/${MODEL}/${TYPE}/G-MRGB`);
	await expect(page.getByRole("alert")).toBeVisible();
});
