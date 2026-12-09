/**
 * Right-click › "World around <node>…" on a board's canvas, on the dev Graph (`E2E_GRAPH`): the
 * World dialog opens on Neighbourhood seeded from the node, saving says so under the board, and
 * Switch to it moves the board into the new World. The board and the World are removed afterwards.
 */
import {
	type APIRequestContext,
	expect,
	type Page,
	request,
	test,
} from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";
import { signIn } from "./users";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";

let api: APIRequestContext;
let boardId = "";
let worldName = "";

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
	if (worldName)
		await api.delete(`/api/graphs/${E2E_GRAPH}/worlds/${worldName}`);
	if (boardId) await api.delete(`/api/graphs/${E2E_GRAPH}/boards/${boardId}`);
	await api.dispose();
});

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

test("a node's menu makes a World around it, and the board can switch to it", async ({
	page,
}) => {
	test.setTimeout(120_000);
	const made = await api.post(`/api/graphs/${E2E_GRAPH}/boards`, {
		data: {
			title: "e2e world around",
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
	});
	expect(made.ok(), await made.text()).toBe(true);
	boardId = (await made.json()).id;

	await signIn(page, E2E_USER);
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${boardId}`);
	const panelId = `${boardId}:canvas`;
	await expect
		.poll(() => nodeIds(page, panelId).then((n) => n.length), {
			timeout: 30_000,
		})
		.toBeGreaterThan(0);
	const [id] = await nodeIds(page, panelId);

	await rightClick(page, panelId, id);
	const around = row(page, /^World around .+…$/);
	await expect(around).toBeVisible();
	const label = (await around.innerText()).replace(/^World around |…$/g, "");
	await around.click();

	const dialog = page.getByRole("dialog");
	await expect(dialog.getByText(`New World in ${E2E_GRAPH}`)).toBeVisible();
	await expect(
		dialog.getByRole("tab", { name: "Neighbourhood" }),
	).toHaveAttribute("aria-selected", "true");
	await expect(dialog.getByLabel("Seed type")).toContainText("airport");
	await expect(dialog.getByLabel("condition 1 value")).toHaveValue(label);
	worldName = `around-${label.toLowerCase()}`;
	await dialog.getByRole("tab", { name: "Models and types" }).click();
	await expect(dialog.getByLabel("Name")).toHaveValue(worldName);

	await dialog.getByRole("button", { name: "Create World" }).click();
	await expect(page.getByRole("dialog")).toHaveCount(0);
	const saved = page.getByRole("status").filter({ hasText: /^Saved World/ });
	await expect(saved).toContainText(worldName);
	await expect(saved).toContainText("this board stays in");
	await expect(
		saved.getByRole("button", { name: "Open its page" }),
	).toBeVisible();

	// Dismiss hides the line.
	await saved.getByRole("button", { name: "Dismiss" }).click();
	await expect(saved).toHaveCount(0);

	// Make it again, then switch to it.
	await api.delete(`/api/graphs/${E2E_GRAPH}/worlds/${worldName}`);
	await rightClick(page, panelId, id);
	await row(page, /^World around .+…$/).click();
	await page
		.getByRole("dialog")
		.getByRole("button", { name: "Create World" })
		.click();
	await page.getByRole("button", { name: "Switch to it" }).click();
	await expect(page).toHaveURL(new RegExp(`world=${worldName}`));
});
