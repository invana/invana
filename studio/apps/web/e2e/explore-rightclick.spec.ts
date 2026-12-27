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

async function makeBoard(
	title: string,
	steps: unknown[] = [],
): Promise<string> {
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
											steps,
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
async function openBoard(page: Page, title: string, steps: unknown[] = []) {
	const id = await makeBoard(title, steps);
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
					edges(): Iterable<{ id: string }>;
					hideEdge(id: string): void;
					hiddenEdgeCount(): number;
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

/** Expands the board's first node with a route, and returns how many nodes the canvas then holds. */
async function expandRoutes(page: Page, panelId: string) {
	const id = await nodeWithRoutes(page, panelId);
	const before = await nodeCount(page, panelId);
	await rightClick(page, panelId, id);
	await page.getByRole("menuitem", { name: "Expand along" }).hover();
	await row(page, /^route → airport/).click();
	await expect.poll(() => nodeCount(page, panelId)).toBeGreaterThan(before);
	return nodeCount(page, panelId);
}

/** Waits for `board`'s read, or for the question whether to drop canvas work, which is answered Cancel. */
async function readOrCancel(
	page: Page,
	board: string,
	act: () => Promise<void>,
) {
	const read = page
		.waitForResponse(
			(r) =>
				r.request().method() === "POST" &&
				r.url().includes(`/boards/${board}/read`),
		)
		.then(() => "read" as const);
	read.catch(() => {});
	await act();
	const dialog = page.getByRole("alertdialog");
	const asked = dialog.waitFor().then(() => "asked" as const);
	asked.catch(() => {});
	const first = await Promise.race([read, asked]);
	if (first === "asked") {
		await dialog.getByRole("button", { name: "Cancel" }).click();
		await expect(dialog).toBeHidden();
	}
}

/** Two boards of the same airports; the first is open. */
async function twoBoards(page: Page, name: string) {
	const title = `${name} ${Date.now()}`;
	const other = await makeBoard(`${title} other`);
	const panelId = await openBoard(page, `${title} worked`);
	const tab = (which: string) =>
		page.getByRole("tab", { name: new RegExp(`${title} ${which}`) });
	const openOther = async () => {
		await page.getByText(/^All\s*\d+$/).click();
		await page.getByText(`${title} other`, { exact: true }).click();
	};
	return { other, panelId, tab, openOther };
}

/** Back on the worked board, once its canvas is still. */
async function backTo(
	page: Page,
	panelId: string,
	tab: import("@playwright/test").Locator,
) {
	await tab.click();
	await expect(tab).toHaveAttribute("aria-selected", "true");
	const [first] = await nodeIds(page, panelId);
	await settled(page, panelId, first);
}

test("opening another board keeps what was expanded on this one", async ({
	page,
}) => {
	const { other, panelId, tab, openOther } = await twoBoards(page, "e2e open");
	const expanded = await expandRoutes(page, panelId);

	await readOrCancel(page, other, openOther);

	await backTo(page, panelId, tab("worked"));
	expect(await nodeCount(page, panelId)).toBe(expanded);
});

test("refreshing another board keeps what was expanded on this one, or asks first", async ({
	page,
}) => {
	const { panelId, other, tab, openOther } = await twoBoards(
		page,
		"e2e refresh",
	);
	await openOther();
	await expect(tab("other")).toHaveAttribute("aria-selected", "true");
	await expect(page.getByText(/· Default · [\d,.]+ ms/).last()).toBeVisible();
	await backTo(page, panelId, tab("worked"));
	const expanded = await expandRoutes(page, panelId);
	await tab("other").click();
	await expect(tab("other")).toHaveAttribute("aria-selected", "true");

	await readOrCancel(page, other, () =>
		page.getByRole("button", { name: "Refresh", exact: true }).click(),
	);

	await backTo(page, panelId, tab("worked"));
	expect(await nodeCount(page, panelId)).toBe(expanded);
});

test("Refresh names a hidden edge and asks, and Cancel keeps it hidden", async ({
	page,
}) => {
	const panelId = await openBoard(page, "e2e hidden edge", [
		{ via: "AirRoutes.route", direction: "out", to: "AirRoutes.airport" },
	]);

	const hidden = () =>
		page.evaluate((pid) => {
			const engine = (
				globalThis as unknown as {
					__invanaExploreCanvases: Record<string, Engine>;
				}
			).__invanaExploreCanvases[pid];
			const layer = [...engine.layers.layers.values()].find((l) => l.store);
			return layer?.store?.hiddenEdgeCount() ?? 0;
		}, panelId);
	await page.evaluate((pid) => {
		const engine = (
			globalThis as unknown as {
				__invanaExploreCanvases: Record<string, Engine>;
			}
		).__invanaExploreCanvases[pid];
		const store = [...engine.layers.layers.values()].find(
			(l) => l.store,
		)?.store;
		const [edge] = store?.edges() ?? [];
		if (!edge) throw new Error("the board drew no edge");
		store?.hideEdge(edge.id);
	}, panelId);
	expect(await hidden()).toBe(1);

	await page.getByRole("button", { name: "Refresh", exact: true }).click();
	const dialog = page.getByRole("alertdialog");
	await expect(dialog).toContainText(/\b1 (hidden )?edge/i);
	await expect(dialog).not.toContainText(/expanded node/);
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toBeHidden();
	expect(await hidden()).toBe(1);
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
