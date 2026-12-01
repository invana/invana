/**
 * Explore's right-click menu on a board's canvas, on the dev Graph (`E2E_GRAPH`):
 * a node expands along one edge type and collapses back, and "Hide every
 * airport" counts what it hid, which Undo and Show all bring back. The boards
 * the specs make are removed afterwards.
 */
import {
	type APIRequestContext,
	expect,
	type Page,
	request,
	test,
} from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";

let api: APIRequestContext;
const boards: string[] = [];

async function ok(response: Promise<import("@playwright/test").APIResponse>) {
	const r = await response;
	expect(r.ok(), `${r.url()} → ${r.status()} ${await r.text()}`).toBe(true);
	return r.status() === 204 ? null : r.json();
}

async function makeBoard(title: string): Promise<string> {
	const board = await ok(
		api.post(`/api/graphs/${E2E_GRAPH}/boards`, {
			data: {
				title,
				world: "default",
				spec: {
					version: 1,
					rows: [
						{
							panels: [
								{
									id: "canvas",
									kind: "canvas",
									title: "airports",
									source: {
										kind: "plan",
										plan: {
											start: { type: "AirRoutes.airport", where: [] },
											steps: [],
											limit: 10,
										},
									},
									options: {},
								},
							],
						},
					],
				},
			},
		}),
	);
	boards.push(board.id);
	return board.id;
}

test.beforeAll(async () => {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await ok(
		anon.post("/api/auth/login", {
			data: { username: E2E_USER, password: E2E_PASSWORD },
		}),
	);
	await anon.dispose();
	api = await request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${login.access_token}` },
	});
});

test.afterAll(async () => {
	for (const id of boards)
		await api.delete(`/api/graphs/${E2E_GRAPH}/boards/${id}`);
	await api.dispose();
});

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
}

/** Opens a fresh board and waits until its canvas has drawn. Returns the canvas panel id. */
async function openBoard(page: Page, title: string) {
	const id = await makeBoard(title);
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${id}`);
	const panelId = `${id}:canvas`;
	await expect
		.poll(() => nodeIds(page, panelId).then((n) => n.length), {
			timeout: 30_000,
		})
		.toBeGreaterThan(0);
	return panelId;
}

type Engine = {
	layers: {
		layers: Map<
			string,
			{
				store?: {
					getNode(id: string): { position: { x: number; y: number } };
					nodeCount(): number;
					nodes(): Iterable<{ id: string }>;
				};
			}
		>;
	};
	camera: { toScreen(x: number, y: number): { x: number; y: number } };
};

/** The ids of the nodes the canvas holds, in the order the store lists them. */
function nodeIds(page: Page, panelId: string): Promise<string[]> {
	return page.evaluate((pid) => {
		const engine = (
			globalThis as unknown as {
				__invanaExploreCanvases?: Record<string, Engine>;
			}
		).__invanaExploreCanvases?.[pid];
		const layer = [...(engine?.layers.layers.values() ?? [])].find(
			(l) => l.store,
		);
		return [...(layer?.store?.nodes() ?? [])].map((n) => String(n.id));
	}, panelId);
}

function nodeCount(page: Page, panelId: string): Promise<number> {
	return nodeIds(page, panelId).then((n) => n.length);
}

/** Where a node is drawn, in page coordinates. */
async function at(page: Page, panelId: string, id: string) {
	const point = await page.evaluate(
		({ pid, nodeId }) => {
			const engine = (
				globalThis as unknown as {
					__invanaExploreCanvases: Record<string, Engine>;
				}
			).__invanaExploreCanvases[pid];
			const layer = [...engine.layers.layers.values()].find((l) => l.store);
			const { x, y } = layer?.store?.getNode(nodeId)?.position ?? {
				x: 0,
				y: 0,
			};
			return engine.camera.toScreen(x, y);
		},
		{ pid: panelId, nodeId: id },
	);
	const box = await page.locator("canvas").first().boundingBox();
	return { x: (box?.x ?? 0) + point.x, y: (box?.y ?? 0) + point.y };
}

/** Waits until the canvas stops moving: a re-layout after new data animates. */
async function settled(page: Page, panelId: string, id: string) {
	let last = "";
	await expect
		.poll(
			async () => {
				const now = JSON.stringify(await at(page, panelId, id));
				const still = now === last;
				last = now;
				return still;
			},
			{ intervals: [300], timeout: 20_000 },
		)
		.toBe(true);
}

async function rightClick(page: Page, panelId: string, id: string) {
	await settled(page, panelId, id);
	const p = await at(page, panelId, id);
	await page.mouse.click(p.x, p.y, { button: "right" });
	await expect(page.getByRole("menu").first()).toBeVisible();
}

const row = (page: Page, name: string | RegExp) =>
	page.getByRole("menu").getByRole("button", { name });

/** A node of the board whose expand options include a `route` row, and its label. */
async function nodeWithRoutes(page: Page, panelId: string) {
	for (const id of await nodeIds(page, panelId)) {
		const r = await api.get(
			`/api/graphs/${E2E_GRAPH}/nodes/${encodeURIComponent(id)}/expand?world=default`,
		);
		if (r.ok() && JSON.stringify(await r.json()).includes("route")) return id;
	}
	throw new Error("no drawn node has a route edge");
}

test("a node expands along an edge type from its menu and collapses back", async ({
	page,
}) => {
	const panelId = await openBoard(page, "e2e right-click expand");
	const id = await nodeWithRoutes(page, panelId);
	const before = await nodeCount(page, panelId);

	await rightClick(page, panelId, id);
	for (const name of [/^Expand(\s*[\d,]+)?$/, /^Expand out/, /^Expand in/])
		await expect(row(page, name).first()).toBeVisible();
	const alongRow = page.getByRole("menuitem", { name: "Expand along" });
	await expect(alongRow).toBeVisible();
	await expect(
		row(page, /^Collapse — nothing expanded from .+ yet/),
	).toBeDisabled();

	await alongRow.hover();
	const along = row(page, /^route → airport/);
	await expect(along).toBeVisible();
	await expect(page.getByRole("menu").getByText("AirRoutes.")).toHaveCount(0);
	await along.click();

	const status = page.getByText(/^Added/).first();
	await expect(status).toBeVisible();
	await expect(page.getByRole("button", { name: "Undo" })).toBeVisible();
	await expect.poll(() => nodeCount(page, panelId)).toBeGreaterThan(before);

	await rightClick(page, panelId, id);
	await expect(row(page, /^Collapse.*\d+ of \d+/)).toBeVisible();
	await row(page, /^Collapse.*\d+ of \d+/).click();
	await expect(page.getByText(/^Collapsed/).first()).toBeVisible();
	await expect.poll(() => nodeCount(page, panelId)).toBe(before);
});

test("Hide every airport says how many are hidden, and Undo and Show all bring them back", async ({
	page,
}) => {
	const panelId = await openBoard(page, "e2e right-click hide");
	const [id] = await nodeIds(page, panelId);

	const hide = async () => {
		await rightClick(page, panelId, id);
		await row(page, /^Hide every airport/).click();
		await expect(page.getByText(/^\d+ hidden/).first()).toBeVisible();
		await expect(page.getByRole("button", { name: "Show all" })).toBeVisible();
		await expect(page.getByRole("button", { name: "Undo" })).toBeVisible();
	};

	await hide();
	await page.getByRole("button", { name: "Undo" }).click();
	await expect(page.getByText(/^\d+ hidden/)).toHaveCount(0);
	await expect(page.getByRole("button", { name: "Show all" })).toHaveCount(0);

	await hide();
	await page.getByRole("button", { name: "Show all" }).click();
	await expect(page.getByText(/^\d+ hidden/)).toHaveCount(0);
});
