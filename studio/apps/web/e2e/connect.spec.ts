/**
 * The Connect tool on the global model, on a throwaway Graph over the test
 * TinkerGraph (the e2e databases), which manages no
 * indexes: two published models, Fleet (Aircraft, Operator) and Ports (Port),
 * with Operator already stitched to Port. A person drags Aircraft onto Port and
 * declares an anchor stitch; drags Aircraft onto Operator, checks the edge
 * type against the (empty) data and adds it to Fleet's draft, then opens it on
 * the board and adds a property; and is refused Operator onto Port, whose
 * stitch opens.
 * The Graph and its connection are removed afterwards.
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
const GRAPH = `e2e-connect-${Date.now()}`;

let api: APIRequestContext;
let connectionId = "";

async function ok(response: Promise<import("@playwright/test").APIResponse>) {
	const r = await response;
	expect(r.ok(), `${r.url()} → ${r.status()} ${await r.text()}`).toBe(true);
	return r.status() === 204 ? null : r.json();
}

async function publish(model: string, types: [string, string][]) {
	const at = `/api/graphs/${GRAPH}/models`;
	await ok(api.post(at, { data: { name: model } }));
	for (const [name, key] of types)
		await ok(
			api.post(`${at}/${model}/draft/node-types`, {
				data: {
					name,
					label: `E2E${name}`,
					properties: [{ name: key, key: true, required: true }],
				},
			}),
		);
	await ok(api.post(`${at}/${model}/publish`, { data: { note: "e2e" } }));
}

/** Where a type is drawn, in page coordinates. */
async function at(page: Page, id: string) {
	const point = await page.evaluate((nodeId) => {
		type Board = {
			layers: {
				layers: Map<
					string,
					{
						store?: {
							getNode(id: string): { position: { x: number; y: number } };
						};
					}
				>;
			};
			camera: { toScreen(x: number, y: number): { x: number; y: number } };
		};
		const board = (globalThis as unknown as { __invanaModellerApp: Board })
			.__invanaModellerApp;
		const layer = [...board.layers.layers.values()].find((l) => l.store);
		const { x, y } = layer?.store?.getNode(nodeId)?.position ?? { x: 0, y: 0 };
		return board.camera.toScreen(x, y);
	}, id);
	const box = await page.locator("canvas").first().boundingBox();
	return { x: (box?.x ?? 0) + point.x, y: (box?.y ?? 0) + point.y };
}

/** Waits until the board stops moving: a re-layout after new data animates. */
async function settled(page: Page, id: string) {
	let last = "";
	await expect
		.poll(
			async () => {
				const now = JSON.stringify(await at(page, id));
				const still = now === last;
				last = now;
				return still;
			},
			{ intervals: [300] },
		)
		.toBe(true);
}

async function drag(page: Page, from: string, to: string) {
	await settled(page, from);
	const a = await at(page, from);
	const b = await at(page, to);
	await page.mouse.move(a.x, a.y);
	await page.mouse.down();
	await page.mouse.move(b.x, b.y, { steps: 12 });
	await page.mouse.up();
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
	const connection = await ok(
		api.post("/api/connections", {
			data: {
				name: GRAPH,
				kind: "tinkergraph",
				config: { url: "ws://localhost:8183/gremlin" },
			},
		}),
	);
	connectionId = connection.id;
	await ok(
		api.post("/api/graphs", {
			data: { name: GRAPH, connection_id: connectionId },
		}),
	);
	await publish("Fleet", [
		["Aircraft", "tail"],
		["Operator", "code"],
	]);
	await publish("Ports", [["Port", "code"]]);
	await ok(
		api.post(`/api/graphs/${GRAPH}/stitches`, {
			data: {
				kind: "anchor",
				from_model: "Fleet",
				from_type: "Operator",
				from_property: "code",
				to_model: "Ports",
				to_type: "Port",
				to_property: "code",
			},
		}),
	);
});

test.afterAll(async () => {
	await ok(api.delete(`/api/graphs/${GRAPH}`));
	await ok(api.delete(`/api/connections/${connectionId}`));
	await api.dispose();
});

test("Connect declares a stitch across models, adds an edge type inside one, and refuses a pair already linked", async ({
	page,
}) => {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
	await page.goto(`/g/${GRAPH}/model`);
	await page.waitForFunction(
		() =>
			!!(globalThis as { __invanaModellerApp?: unknown }).__invanaModellerApp,
	);
	await page.getByRole("button", { name: "Connect two types" }).click();

	// Across two models: an anchor stitch, checked, then declared.
	await drag(page, "Fleet.Aircraft", "Ports.Port");
	const stitch = page.getByRole("form", { name: "Declare a stitch" });
	// The form is the card's body; its actions are the card's footer.
	const stitchCard = page.getByRole("region", { name: "Declare a stitch" });
	await stitch.getByLabel("Aircraft property").click();
	await page.getByRole("option", { name: "tail" }).click();
	await stitch.getByLabel("Port property").click();
	await page.getByRole("option", { name: "code" }).click();
	await stitchCard.getByRole("button", { name: "Check" }).click();
	await expect(stitch.getByRole("status")).toContainText(
		"sampled values match",
	);
	await stitchCard.getByRole("button", { name: "Declare" }).click();
	await expect(stitch).toHaveCount(0);
	const stitches = await ok(api.get(`/api/graphs/${GRAPH}/stitches`));
	expect(
		stitches.map(
			(s: { from_type: string; to_type: string }) =>
				`${s.from_type}>${s.to_type}`,
		),
	).toContain("Aircraft>Port");

	// Inside one model: an edge type for its draft.
	await drag(page, "Fleet.Aircraft", "Fleet.Operator");
	const edge = page.getByRole("form", { name: "New edge type" });
	const edgeCard = page.getByRole("region", { name: "New edge type" });
	await edge.getByLabel("Name").fill("OPERATED_BY");
	await edgeCard.getByRole("button", { name: "Check" }).click();
	await expect(edge.getByRole("status")).toContainText("in a sample of");
	await edgeCard.getByRole("button", { name: "Add to the draft" }).click();
	await expect(edge).toHaveCount(0);
	const fleet = await ok(api.get(`/api/graphs/${GRAPH}/models/Fleet`));
	expect(
		fleet.draft_version.edge_types.map((e: { name: string }) => e.name),
	).toContain("OPERATED_BY");

	// The edge type on the board: its card, and a property into the draft.
	await page.getByRole("button", { name: "Connect two types" }).click();
	await settled(page, "Fleet.Aircraft");
	const a = await at(page, "Fleet.Aircraft");
	const b = await at(page, "Fleet.Operator");
	await page.mouse.click((a.x + b.x) / 2, (a.y + b.y) / 2);
	const card = page.getByRole("region", { name: "OPERATED_BY, selected" });
	await card.getByRole("button", { name: "Add property" }).click();
	const property = page.getByRole("dialog");
	await property.getByLabel("Name", { exact: true }).fill("since");
	await property.getByRole("button", { name: "Save to draft" }).click();
	await expect(card.getByText("since")).toBeVisible();
	const staged = await ok(api.get(`/api/graphs/${GRAPH}/models/Fleet`));
	expect(
		staged.draft_version.edge_types
			.find((e: { name: string }) => e.name === "OPERATED_BY")
			.properties.map((p: { name: string }) => p.name),
	).toEqual(["since"]);
	await card.getByRole("button", { name: "Close" }).click();
	await page.getByRole("button", { name: "Connect two types" }).click();

	// A pair already stitched: refused, and its stitch opens.
	await drag(page, "Fleet.Operator", "Ports.Port");
	await expect(page.getByText(/already stitched/)).toBeVisible();
	await expect(
		page.getByRole("region", { name: "Stitch, selected" }),
	).toContainText("code = code");
});
