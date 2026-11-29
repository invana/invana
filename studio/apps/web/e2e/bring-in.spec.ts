/**
 * Loads › Bring in what you have: with no loads the empty state offers the modal, which has
 * a Model lane and a Data lane, a Later row, and a Data row that opens the Upload dialog.
 *
 * It runs on a throwaway Graph over the test Neo4j with a published model and no loads, so
 * the shared airways load history cannot hide the empty state.
 */
import {
	type APIRequestContext,
	type APIResponse,
	expect,
	request,
	test,
} from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";
import { signIn } from "./users";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const RUN = Date.now();
const GRAPH = `e2e-bring-${RUN}`;
const MODEL = "Air";

let api: APIRequestContext;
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

test.beforeAll(async () => {
	api = await as(E2E_USER);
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
				name: "Airport",
				label: `E2EBring${RUN}`,
				properties: [{ name: "code", key: true }, { name: "desc" }],
			},
		}),
	);
	await ok(api.post(`${models}/${MODEL}/publish`, { data: { note: "e2e" } }));
});

test.afterAll(async () => {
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
	await api.dispose();
});

test("Loads opens Bring in what you have and its Upload row opens Upload", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto(`/g/${GRAPH}/model/loads`);
	await expect(page.getByText("No loads yet")).toBeVisible();

	await page.getByRole("button", { name: "Bring in what you have" }).click();
	const modal = page.getByRole("dialog", { name: "Bring in what you have" });
	await expect(modal.getByRole("region", { name: /^Model/ })).toBeVisible();
	await expect(modal.getByRole("region", { name: /^Data/ })).toBeVisible();
	await expect(modal.getByText("SHACL in")).toBeVisible();

	await modal.getByRole("button", { name: /Upload a file/ }).click();
	await expect(
		page
			.getByRole("dialog")
			.getByText(/^Upload/)
			.first(),
	).toBeVisible();
});
