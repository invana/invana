/**
 * Explore on the dev Graph (`E2E_GRAPH`, `e2e-airways` by default): drawing a node
 * type opens a board with one canvas panel read in the default World, Refresh
 * reads again and Delete removes it; a two-panel board drops a panel; a World
 * that lists only another model refuses the panel on the hidden model while
 * the other fills; and the assistant, thinking with an LLM that takes tools,
 * lays out a board and adds a panel to it. Boards and Worlds the specs make
 * are removed afterwards.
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
const WORLD = `e2e-explore-${Date.now()}`;
const SHOTS =
	"/private/tmp/claude-501/-Users-ravi-merugu-Projects-invana-invana/3d8d7ccc-6d00-45be-b798-6e9a580ebc82/scratchpad/explore-shots";

let api: APIRequestContext;
let counts: { model: string; type: string; count: number }[] = [];
const boards: string[] = [];
let before: string[] = [];
let worldMade = false;

async function ok(response: Promise<import("@playwright/test").APIResponse>) {
	const r = await response;
	expect(r.ok(), `${r.url()} → ${r.status()} ${await r.text()}`).toBe(true);
	return r.status() === 204 ? null : r.json();
}

/** A canvas or table panel reading `type` (`Model.type`) in a plan. */
const panel = (id: string, kind: "canvas" | "table", type: string) => ({
	id,
	kind,
	title: `${id} · ${type}`,
	source: {
		kind: "plan",
		plan: { start: { type, where: [] }, steps: [], limit: 10 },
	},
	options: {},
});

async function makeBoard(
	title: string,
	panels: ReturnType<typeof panel>[],
): Promise<string> {
	const board = await ok(
		api.post(`/api/graphs/${E2E_GRAPH}/boards`, {
			data: {
				title,
				world: "default",
				spec: { version: 1, rows: [{ panels }] },
			},
		}),
	);
	boards.push(board.id);
	return board.id;
}

async function boardIds(): Promise<string[]> {
	const list = await ok(
		api.get(`/api/graphs/${E2E_GRAPH}/boards?world=default`),
	);
	return list.map((b: { id: string }) => b.id);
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
	counts = await ok(api.get(`/api/graphs/${E2E_GRAPH}/records/counts`));
	before = await boardIds();
});

test.afterAll(async () => {
	// Boards the assistant made are the caller's too: every one not there before goes.
	for (const id of await boardIds())
		if (!before.includes(id) && !boards.includes(id)) boards.push(id);
	for (const id of boards)
		await ok(api.delete(`/api/graphs/${E2E_GRAPH}/boards/${id}`));
	if (worldMade)
		await ok(api.delete(`/api/graphs/${E2E_GRAPH}/worlds/${WORLD}`));
	await api.dispose();
});

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
}

test("a person draws a type from the Model explorer, refreshes the board and deletes it", async ({
	page,
}) => {
	const drawn = counts.find(
		(c) => c.model === "AirRoutes" && c.type === "airport",
	);
	expect(drawn, "the Graph lists node types").toBeTruthy();
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/model`);
	await page.getByRole("button", { name: "Products", exact: true }).click();
	await page.getByRole("menuitemcheckbox", { name: /^Explore/ }).click();
	await expect(page).toHaveURL(new RegExp(`/g/${E2E_GRAPH}/explore`));
	await expect(page.getByRole("button", { name: "Graph" })).toBeVisible();
	await expect(
		page.getByRole("button", { name: "World for a new board" }),
	).toBeVisible();
	await expect(
		page.getByRole("heading", { name: "Boards explorer" }),
	).toBeVisible();

	// Types live in the Model explorer; the view stays picked while the drawn board opens.
	await page.getByRole("button", { name: "Model explorer" }).click();
	await page
		.getByRole("button", { name: new RegExp(`^${drawn?.type} `) })
		.click();
	await expect(page).toHaveURL(/\/explore\/boards\//);
	await expect(page.getByText(/Read \d{1,2}:\d{2}.* · just now/)).toBeVisible();
	await expect(
		page.getByText(/\d{1,2}:\d{2}.* · Default · [\d,.]+ ms/),
	).toBeVisible();
	await expect(
		page.getByRole("heading", { name: "Model explorer" }),
	).toBeVisible();
	// The canvas fills the board's height and draws the 25 the engine read.
	const canvas = page.locator("canvas").first();
	await expect(canvas).toBeVisible();
	await expect
		.poll(async () => (await canvas.boundingBox())?.height)
		.toBeGreaterThan(300);
	const id = page.url().match(/\/boards\/([^/?]+)/)?.[1];
	const read = await ok(api.post(`/api/graphs/${E2E_GRAPH}/boards/${id}/read`));
	expect(read.panels[0].status).toBe("ok");
	expect(read.panels[0].nodes).toHaveLength(25);
	await page.waitForTimeout(1500);
	await page.screenshot({ path: `${SHOTS}/drawn-board.png` });

	// Refresh reads again; nothing was expanded or hidden, so nothing is asked.
	await page.getByRole("button", { name: "Refresh" }).click();
	await expect(page.getByRole("alertdialog")).toBeHidden();
	await expect(page.getByText(/Read \d{1,2}:\d{2}.* · just now/)).toBeVisible();

	// Delete sits in the board's ⋯ menu, beside Fork.
	await page.getByRole("button", { name: "Board menu" }).click();
	await page.getByText("Delete…", { exact: true }).click();
	const dialog = page.getByRole("alertdialog");
	await expect(dialog).toContainText(`Delete board ${drawn?.type}?`);
	await dialog.getByRole("button", { name: "Delete", exact: true }).click();
	await expect(dialog).toBeHidden();
	await expect(page).toHaveURL(new RegExp(`/g/${E2E_GRAPH}/explore(\\?|$)`));
	const left = await ok(
		api.get(`/api/graphs/${E2E_GRAPH}/boards?world=default`),
	);
	// By id: boards of the same title left by an earlier failed run are not this one.
	expect(left.filter((b: { id: string }) => b.id === id)).toEqual([]);
});

test("a board of a canvas and a table drops the table and keeps the canvas", async ({
	page,
}) => {
	const type = "AirRoutes.airport";
	const id = await makeBoard("e2e two panels", [
		panel("canvas", "canvas", type),
		panel("table", "table", type),
	]);
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${id}`);
	await expect(
		page.getByText(/\d{1,2}:\d{2}.* · Default · [\d,.]+ ms/),
	).toHaveCount(2);
	await page.getByRole("button", { name: "Remove panel" }).last().click();
	await page
		.getByRole("alertdialog")
		.getByRole("button", { name: "Remove", exact: true })
		.click();
	await expect(
		page.getByText(/\d{1,2}:\d{2}.* · Default · [\d,.]+ ms/),
	).toHaveCount(1);
	const saved = await ok(api.get(`/api/graphs/${E2E_GRAPH}/boards/${id}`));
	expect(
		saved.spec.rows.flatMap((r: { panels: { id: string }[] }) =>
			r.panels.map((p) => p.id),
		),
	).toEqual(["canvas"]);
});

test("a World that lists another model refuses the panel on the hidden one", async ({
	page,
}) => {
	const models = [...new Set(counts.map((c) => c.model))];
	test.skip(models.length < 2, "needs a Graph with two models");
	const [hidden, shown] = models as [string, string];
	const hiddenType = counts.find((c) => c.model === hidden);
	const shownType = counts.find((c) => c.model === shown);
	await ok(
		api.post(`/api/graphs/${E2E_GRAPH}/worlds`, {
			data: { name: WORLD, models: [shown] },
		}),
	);
	worldMade = true;
	const id = await makeBoard("e2e refused", [
		panel("hidden", "table", `${hidden}.${hiddenType?.type}`),
		panel("shown", "table", `${shown}.${shownType?.type}`),
	]);
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${id}?world=${WORLD}`);
	await expect(page.getByText(/is outside this World/)).toBeVisible();
	await expect(page.getByText(/ask in a board of another World/)).toBeVisible();
	await expect(
		page.getByText(new RegExp(`\\d{1,2}:\\d{2}.* · ${WORLD} · refused`)),
	).toBeVisible();
	// The shown panel is read in the World with its ms; the refused one says so instead.
	await expect(
		page.getByText(new RegExp(`\\d{1,2}:\\d{2}.* · ${WORLD} · [\\d,.]+ ms`)),
	).toHaveCount(1);
	await expect(page.getByRole("table")).toHaveCount(1);
	await page.screenshot({ path: `${SHOTS}/refused-panel.png` });
});

test("a board left open 20 minutes marks each panel's read time and reads nothing again", async ({
	page,
}) => {
	const type = "AirRoutes.airport";
	const id = await makeBoard("e2e gone stale", [
		panel("first", "table", type),
		panel("second", "table", type),
	]);
	let reads = 0;
	page.on("request", (r) => {
		if (r.method() === "POST" && r.url().includes(`/boards/${id}/read`))
			reads += 1;
	});
	await page.clock.install();
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${id}`);
	await expect(page.getByRole("table")).toHaveCount(2);
	await expect(page.getByText(/min ago/)).toHaveCount(0);
	const first = reads;

	await page.clock.fastForward("20:00");

	// The header's time and each of the two panels'.
	await expect(page.getByText(/2\d min ago/)).toHaveCount(3);
	expect(reads).toBe(first);
});

test("aggregate panels draw the engine's numbers, an empty one says so and a literal number is refused", async ({
	page,
}) => {
	const airport = "AirRoutes.airport";
	const agg = (
		id: string,
		kind: "metric" | "ranked" | "bars",
		extra: Record<string, unknown>,
		start: Record<string, unknown> = { type: airport },
		steps: unknown[] = [],
	) => ({
		id,
		kind,
		title: id,
		source: { kind: "aggregate", plan: { start, steps }, ...extra },
	});
	const story = {
		id: "story",
		kind: "narrative",
		title: "story",
		options: {
			text: "{rank#1.group} has the most routes out, {rank#1.routes_out}, across {airports.count} airports.",
		},
	};
	const spec = (panels: unknown[]) => ({
		title: "e2e aggregates",
		world: "default",
		spec: { version: 1, rows: [{ panels }] },
	});
	const panels = [
		agg("airports", "metric", { measures: [{ name: "count", fn: "count" }] }),
		agg(
			"rank",
			"ranked",
			{
				group_by: { at: 0, property: "code" },
				measures: [{ name: "routes_out", fn: "count" }],
				order: { by: "routes_out", desc: true },
				limit: 5,
			},
			{ type: airport },
			[{ via: "AirRoutes.route", direction: "out", to: airport }],
		),
		agg("countries", "bars", {
			group_by: { at: 0, property: "country" },
			measures: [{ name: "count", fn: "count" }],
			limit: 8,
		}),
		agg(
			"nothing",
			"ranked",
			{
				group_by: { at: 0, property: "code" },
				measures: [{ name: "count", fn: "count" }],
				order: { by: "count", desc: true },
			},
			{
				type: airport,
				where: [{ property: "code", op: "eq", value: "ZZZZZ" }],
			},
		),
		story,
	];
	const id = await makeBoard("e2e aggregates", panels as never);
	const read = await ok(api.post(`/api/graphs/${E2E_GRAPH}/boards/${id}/read`));
	type Row = { group?: unknown; measures: Record<string, number> };
	const byId = (p: string) =>
		read.panels.find((x: { panel: string }) => x.panel === p);
	for (const p of read.panels)
		expect(p.status, `${p.panel}: ${JSON.stringify(p)}`).toBe("ok");
	const total = byId("airports").rows[0].measures.count as number;
	const top = byId("rank").rows[0] as Row;
	expect(byId("nothing").rows).toHaveLength(0);
	const topGroup = String(Array.isArray(top.group) ? top.group[0] : top.group);
	const topValue = top.measures.routes_out as number;
	expect(total).toBeGreaterThan(1000);

	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${id}`);
	// The total twice: the metric panel's figure, and the narrative citing {airports.count}.
	await expect(
		page.getByText(total.toLocaleString("en-US"), { exact: true }),
	).toHaveCount(2);
	await expect(
		page.getByText("No groups matched this plan in this World."),
	).toBeVisible();
	// The ranked panel is the card whose header reads "rank"; its first row is the engine's first group.
	const rank = page
		.locator("div")
		.filter({ has: page.getByText("rank", { exact: true }), hasText: topGroup })
		.last();
	await expect(rank.locator("span.truncate").nth(1)).toHaveText(topGroup);
	await expect(rank).toContainText(topGroup);
	await expect(rank).toContainText(topValue.toLocaleString("en-US"));

	const text = page.getByText(/has the most routes out/);
	await expect(text).toBeVisible();
	await expect(text).toContainText(
		`${topGroup} has the most routes out, ${topValue.toLocaleString("en-US")}, across ${total.toLocaleString("en-US")} airports.`,
	);
	await expect(text).not.toContainText("{");
	await text.getByText(topGroup, { exact: true }).hover();
	await expect(page.getByRole("tooltip")).toContainText(/rank · row 1/);
	await page.screenshot({ path: `${SHOTS}/aggregates.png` });

	// A written number is refused whole: the engine names the rule and keeps no board.
	const listed = await boardIds();
	const refused = await api.post(`/api/graphs/${E2E_GRAPH}/boards`, {
		data: spec([
			panels[0],
			{
				...story,
				options: { text: "There are 3502 airports." },
			},
		]),
	});
	expect(refused.status()).toBe(422);
	expect(await refused.text()).toContain("board.literal_number");
	expect(await boardIds()).toEqual(listed);
});

test("a Story walks a board step by step, lights its panel and closes clean", async ({
	page,
}) => {
	test.setTimeout(3 * 60_000);
	const airport = "AirRoutes.airport";
	const aggregate = (
		id: string,
		kind: "metric" | "ranked",
		extra: Record<string, unknown>,
		steps: unknown[] = [],
	) => ({
		id,
		kind,
		title: id,
		source: {
			kind: "aggregate",
			plan: { start: { type: airport }, steps },
			...extra,
		},
	});
	const made = await makeBoard("e2e story", [
		panel("map", "canvas", airport),
		panel("list", "table", airport),
		aggregate("airports", "metric", {
			measures: [{ name: "count", fn: "count" }],
		}),
		aggregate(
			"rank",
			"ranked",
			{
				group_by: { at: 0, property: "code" },
				measures: [{ name: "routes_out", fn: "count" }],
				order: { by: "routes_out", desc: true },
				limit: 5,
			},
			[{ via: "AirRoutes.route", direction: "out", to: airport }],
		),
	] as never);
	const plain = await makeBoard("e2e no story", [
		panel("list", "table", airport),
	]);
	await ok(
		api.put(`/api/graphs/${E2E_GRAPH}/boards/${made}/story`, {
			data: {
				title: "e2e tour",
				steps: [
					{
						id: "s1",
						caption: "The graph holds {airports.count} airports.",
						panel: "list",
						focus: { rows: [1, 2] },
					},
					{
						id: "s2",
						caption: "Three of them on the map.",
						panel: "map",
						focus: { rows: [1, 2, 3] },
						camera: "focus",
					},
					{
						id: "s3",
						caption: "The busiest hub sends {rank#1.routes_out} routes out.",
						panel: "rank",
					},
				],
			},
		}),
	);
	const read = await ok(
		api.post(`/api/graphs/${E2E_GRAPH}/boards/${made}/read`),
	);
	for (const s of read.story.steps)
		expect(s.status, JSON.stringify(s)).toBe("ok");
	const total = read.panels.find(
		(p: { panel: string }) => p.panel === "airports",
	).rows[0].measures.count as number;

	await signIn(page);
	// No story, no button.
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${plain}?world=default`);
	await expect(page.getByRole("table")).toBeVisible();
	await expect(
		page.getByRole("button", { name: "Story", exact: true }),
	).toHaveCount(0);

	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${made}?world=default`);
	const presenter = page.getByRole("group", { name: "e2e tour" });
	const focused = page.locator("[data-focused]");
	await expect(
		page.getByRole("button", { name: "Story", exact: true }),
	).toBeVisible();
	await expect(presenter).toHaveCount(0);
	await page.getByRole("button", { name: "Story", exact: true }).click();

	await expect(presenter).toBeVisible();
	await expect(presenter).toContainText("Step 1 / 3");
	await expect(presenter).toContainText(
		`The graph holds ${total.toLocaleString("en-US")} airports.`,
	);
	await expect(presenter).not.toContainText("{");
	await expect(focused).toHaveCount(1);
	await expect(focused).toHaveAttribute("aria-current", "step");
	await expect(focused.getByRole("table")).toBeVisible();
	await expect(
		page.locator("[data-focusable]:not([data-focused])"),
	).not.toHaveCount(0);
	await page.screenshot({ path: `${SHOTS}/story-1.png` });

	await presenter.getByRole("button", { name: "Next" }).click();
	await expect(presenter).toContainText("Step 2 / 3");
	await expect(focused).toHaveCount(1);
	await expect(focused.locator("canvas")).toHaveCount(1);
	await page.screenshot({ path: `${SHOTS}/story-2.png` });

	await presenter.getByRole("button", { name: "Next" }).click();
	await expect(presenter).toContainText("Step 3 / 3");
	await expect(presenter).not.toContainText("{");
	await expect(focused).toHaveCount(1);
	// The focused panel is the ranked one: its top hub is on show.
	await expect(focused.getByText("FRA", { exact: true })).toBeVisible();

	await presenter.getByRole("button", { name: "Close" }).click();
	await expect(presenter).toHaveCount(0);
	await expect(focused).toHaveCount(0);

	// The URL asks for the Story too.
	await page.goto(
		`/g/${E2E_GRAPH}/explore/boards/${made}?story=1&world=default`,
	);
	await expect(presenter).toBeVisible();
	await expect(presenter).toContainText("Step 1 / 3");
	await expect(focused).toHaveCount(1);
});

test.describe("the assistant", () => {
	// A small LLM samples and may not call the tool; one retry of the whole conversation.
	test.describe.configure({ retries: 2 });
	test("lays out a board and adds a panel to it", async ({ page }) => {
		test.setTimeout(8 * 60_000);
		await signIn(page);
		await page.goto(`/g/${E2E_GRAPH}/explore`);
		await page.getByRole("button", { name: "Assistant" }).click();
		const fresh = async () => {
			await page.getByRole("button", { name: "New conversation" }).click();
		};
		const ask = async (q: string) => {
			await page.getByRole("textbox", { name: "Ask the assistant" }).fill(q);
			await page.keyboard.press("Enter");
			// Stop appears a moment after Enter: wait for it, or the next check passes before the turn starts.
			const stop = page.getByRole("button", { name: "Stop", exact: true });
			await stop.waitFor({ state: "visible", timeout: 15_000 }).catch(() => {});
			await expect(stop).toBeHidden({ timeout: 120_000 });
		};
		// A small LLM samples: ask up to twice for the board.
		for (let i = 0; i < 2 && !/\/boards\//.test(page.url()); i++) {
			await fresh();
			await ask("Draw the airports on a board");
			await page.waitForTimeout(3000);
		}
		await expect(page).toHaveURL(/\/explore\/boards\//);
		await page.waitForTimeout(1500);
		const canvas = page.locator("canvas").first();
		await expect(canvas).toBeVisible();
		// The LLM lays the board out: a lone canvas row without a height fills the board; a spec of several rows or its own height is the LLM's call.
		const id = page.url().match(/\/boards\/([^/?]+)/)?.[1];
		const made = await ok(api.get(`/api/graphs/${E2E_GRAPH}/boards/${id}`));
		const rows: { height?: number | null }[] = made.spec.rows;
		if (rows.length === 1 && !rows[0]?.height)
			await expect
				.poll(async () => (await canvas.boundingBox())?.height)
				.toBeGreaterThan(300);
		await page.screenshot({ path: `${SHOTS}/assistant-board.png` });
		await ask("Add a table of the same airports");
		await expect(page.getByText("Added", { exact: true })).toBeVisible();
	});
});

test("a map panel draws the airports on a basemap and refuses a type with no position", async ({
	page,
}) => {
	test.setTimeout(3 * 60_000);
	const shots =
		"/private/tmp/claude-501/-Users-ravi-merugu-Projects-invana-invana/e59a6c02-f7dd-4b24-aeed-0ab2b7936955/scratchpad";
	const airport = "AirRoutes.airport";
	const mapPanel = (id: string, type: string) => ({
		id,
		kind: "map",
		title: "airports map",
		source: { kind: "plan", plan: { start: { type }, limit: 50 } },
	});
	const spec = (title: string, type: string) => ({
		title,
		world: "default",
		spec: { version: 1, rows: [{ panels: [mapPanel("airports-map", type)] }] },
	});

	const made = await ok(
		api.post(`/api/graphs/${E2E_GRAPH}/boards`, {
			data: spec("e2e map", airport),
		}),
	);
	boards.push(made.id);
	const read = await ok(
		api.post(`/api/graphs/${E2E_GRAPH}/boards/${made.id}/read`),
	);
	const read0 = read.panels[0];
	expect(read0.status, JSON.stringify(read0).slice(0, 400)).toBe("ok");
	expect(Object.keys(read0.geo)).toContain(airport);
	expect(read0.nodes.length).toBeGreaterThan(0);
	expect(read.map_basemap).toBe("themed");

	// A type with no geo is refused at create and no board is kept.
	const bare = counts.find(
		(c) =>
			c.model === "AirRoutes" &&
			["country", "continent", "airline"].includes(c.type),
	);
	expect(bare, "a node type with no position").toBeTruthy();
	const listed = await boardIds();
	const refused = await api.post(`/api/graphs/${E2E_GRAPH}/boards`, {
		data: spec("e2e no geo", `AirRoutes.${bare?.type}`),
	});
	expect(refused.status()).toBe(422);
	expect(await refused.text()).toContain("board.bad_source");
	expect(await boardIds()).toEqual(listed);

	const errors: string[] = [];
	page.on("console", (m) => {
		if (m.type() === "error") errors.push(`console: ${m.text()}`);
	});
	page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));

	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${made.id}?world=default`);
	const title = page.getByText("airports map", { exact: true }).first();
	await expect(title).toBeVisible();
	const card = page
		.locator("[data-focusable]")
		.filter({ hasText: "airports map" })
		.first();
	const scope = (await card.count()) ? card : page.locator("main");
	const canvas = scope.locator("canvas").first();
	await expect(canvas).toBeVisible();
	const box = await canvas.boundingBox();
	expect(box?.width ?? 0).toBeGreaterThan(0);
	expect(box?.height ?? 0).toBeGreaterThan(0);
	await expect(scope.getByText(/Studio cannot draw/)).toHaveCount(0);
	await expect(page.getByText(/Studio cannot draw/)).toHaveCount(0);
	await page.waitForTimeout(3000);
	await page.screenshot({ path: `${shots}/ex10-map.png`, fullPage: true });
	await scope.screenshot({ path: `${shots}/ex10-map-panel.png` });
	expect(errors.filter((e) => e.startsWith("pageerror"))).toEqual([]);
});
