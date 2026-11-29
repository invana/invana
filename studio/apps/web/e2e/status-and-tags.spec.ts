/**
 * Status and tags on the shared airways Graph: a person tags a property `pii` and deprecates its
 * type in the model draft, publishes, then targets the tag from a guardrail and finds the
 * deprecation note on the type's Records page. Everything is put back afterwards.
 */
import {
	type APIRequestContext,
	expect,
	request,
	test,
} from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";
import { signIn } from "./users";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const SHOTS = process.env.E2E_SHOTS;
const MODEL = "AirRoutes";
const TYPE = "airport";
const PROP = "desc";
const NAME = `e2e tagged ${Date.now()}`;
const MODEL_API = `/api/graphs/${E2E_GRAPH}/models/${MODEL}`;

type Prop = { name: string; tags?: string[] } & Record<string, unknown>;
type NodeType = {
	key: string;
	name: string;
	status: string;
	tags: string[];
	properties: Prop[];
};
type Version = { node_types: NodeType[] };
type ModelBody = {
	active_version: Version | null;
	draft_version: Version | null;
};

let api: APIRequestContext;

async function read(): Promise<ModelBody> {
	return (await (await api.get(MODEL_API)).json()) as ModelBody;
}

function airport(v: Version | null): NodeType | undefined {
	return v?.node_types.find((n) => n.name === TYPE);
}

async function shot(page: import("@playwright/test").Page, name: string) {
	if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` });
}

test.beforeAll(async () => {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await anon.post("/api/auth/login", {
		data: { username: E2E_USER, password: E2E_PASSWORD },
	});
	expect(login.ok()).toBe(true);
	const { access_token } = await login.json();
	await anon.dispose();
	api = await request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${access_token}` },
	});
});

test.afterAll(async () => {
	const rails = await api.get(`/api/graphs/${E2E_GRAPH}/guardrails`);
	if (rails.ok())
		for (const r of (await rails.json()) as { id: string; name: string }[])
			if (r.name === NAME)
				await api.delete(`/api/graphs/${E2E_GRAPH}/guardrails/${r.id}`);

	// Put the type back: approved, no tags on it or its properties, nothing left in a draft.
	let m = await read();
	if (m.draft_version) await api.delete(`${MODEL_API}/draft`);
	m = await read();
	const live = airport(m.active_version);
	if (
		live &&
		(live.status !== "approved" ||
			live.tags.length ||
			live.properties.some((p) => p.tags?.length))
	) {
		await api.post(`${MODEL_API}/draft`);
		const node = airport((await read()).draft_version);
		if (node) {
			await api.patch(`${MODEL_API}/draft/node-types/${node.key}`, {
				data: {
					status: "approved",
					tags: [],
					properties: node.properties.map((p) => ({ ...p, tags: [] })),
				},
			});
			await api.post(`${MODEL_API}/publish`, {
				data: { note: "e2e: put status and tags back" },
			});
		}
		if ((await read()).draft_version) await api.delete(`${MODEL_API}/draft`);
	}
	await api.dispose();
});

test("a person tags a property pii, deprecates its type, and a tag guardrail finds it", async ({
	page,
}) => {
	let m = await read();
	if (!m.draft_version) await api.post(`${MODEL_API}/draft`);
	m = await read();
	const node = airport(m.draft_version);
	expect(node).toBeTruthy();
	expect(node?.properties.map((p) => p.name)).toContain(PROP);
	const typeUrl = `/g/${E2E_GRAPH}/model/models/${MODEL}/types/${node?.key}`;

	await signIn(page, E2E_USER);
	await page.goto(typeUrl);

	// Tag the property in its modal.
	await page.getByRole("button", { name: `Edit ${PROP}` }).click();
	const modal = page.getByRole("dialog");
	await modal.getByLabel("Tags", { exact: true }).fill("pii");
	await modal.getByLabel("Tags", { exact: true }).press("Enter");
	await expect(modal.getByText("pii", { exact: true })).toBeVisible();
	await shot(page, "property-modal-pii");
	await modal.getByRole("button", { name: "Save to draft" }).click();
	await expect(page.getByRole("dialog")).toHaveCount(0);

	// Deprecate the type from the header menu.
	await page.getByRole("button", { name: /^Status/ }).click();
	await page.getByRole("menuitemradio", { name: "deprecated" }).click();
	await expect(
		page.getByText("deprecated", { exact: true }).first(),
	).toBeVisible();
	await expect(page.getByText("Deprecated.")).toBeVisible();
	const cell = page
		.getByRole("row", { name: new RegExp(`^${PROP}\\b`) })
		.first();
	await expect(cell.getByText("pii", { exact: true })).toBeVisible();
	await shot(page, "type-page-deprecated");

	// Publish through the API.
	const pub = await api.post(`${MODEL_API}/publish`, {
		data: { note: "e2e: tag pii and deprecate airport" },
	});
	expect(pub.ok()).toBe(true);

	// A guardrail targeting the tag lists the match with its reason.
	await page.goto(`/g/${E2E_GRAPH}/model/guardrails`);
	await page
		.getByRole("button", { name: /New guardrail/ })
		.first()
		.click();
	const dialog = page.getByRole("dialog");
	await dialog.getByLabel("Name").fill(NAME);
	await dialog.getByRole("radio", { name: /^Masked/ }).check();
	await dialog.getByLabel("Target").fill("tag:pii");
	const matches = dialog.getByRole("status", { name: "What it matches" });
	await expect(matches).toContainText(`${MODEL}.${TYPE}.${PROP}`);
	await expect(matches).toContainText("tagged pii · deprecated");
	await shot(page, "guardrail-tag-pii");
	await dialog.getByRole("button", { name: "Add guardrail" }).click();
	await expect(page.getByRole("dialog")).toHaveCount(0);
	await expect(page.getByRole("row", { name: new RegExp(NAME) })).toBeVisible();

	// The type's Records page carries the same note.
	await page.goto(`/g/${E2E_GRAPH}/model/records/${MODEL}/${TYPE}`);
	await expect(page.getByText("Deprecated.")).toBeVisible();
});

test("a tag that is not lowercase is refused with an alert and adds no chip", async ({
	page,
}) => {
	const m = await read();
	const node = airport(m.active_version);
	await signIn(page, E2E_USER);
	await page.goto(`/g/${E2E_GRAPH}/model/models/${MODEL}/types/${node?.key}`);
	await api.post(`${MODEL_API}/draft`);
	await page.reload();
	await page.getByRole("button", { name: `Edit ${PROP}` }).click();
	const modal = page.getByRole("dialog");
	const field = modal.getByLabel("Tags", { exact: true });
	const chips = modal.getByRole("button", { name: /^Remove / });
	const before = await chips.count();
	await field.fill("Personal Data");
	await field.press("Enter");
	await expect(modal.getByRole("alert")).toBeVisible();
	await expect(chips).toHaveCount(before);
});
