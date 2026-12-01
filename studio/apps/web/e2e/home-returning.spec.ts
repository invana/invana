/**
 * Home for a returning user and the places behind it: the Studio puts the page's
 * place 2 s after a move, Home's Continue card names it and goes back to it, a
 * bare `/g/:graph` opens it, a board that was opened is under Recent boards, Your Graphs has Recent and All tabs,
 * Home shows only what `GET /api/me/home` returns, and a user with no place sees
 * the first-login layout. The board the spec makes is removed afterwards and the
 * owner's place is put back in Explore.
 */
import {
	type APIRequestContext,
	expect,
	type Page,
	request,
	test,
} from "@playwright/test";
import { E2E_FRESH, E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";
import { ensureUser, signIn } from "./users";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";

type Home = {
	returning: boolean;
	continue: { graph: string; place: { label: string } } | null;
	graphs: { name: string }[];
	boards: { id: string; title: string }[];
};

async function login(username: string): Promise<APIRequestContext> {
	const anon = await request.newContext({ baseURL: ENGINE });
	const res = await anon.post("/api/auth/login", {
		data: { username, password: E2E_PASSWORD },
	});
	expect(res.ok(), `login ${username} → ${res.status()}`).toBe(true);
	const { access_token } = await res.json();
	await anon.dispose();
	return request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${access_token}` },
	});
}

async function homeOf(api: APIRequestContext): Promise<Home> {
	const res = await api.get("/api/me/home");
	expect(res.ok(), `home → ${res.status()}`).toBe(true);
	return res.json();
}

/** Goes to ``path`` and waits for the Studio to put that place (after its 2 s). */
async function moveTo(page: Page, path: string) {
	const put = page.waitForResponse(
		(r) =>
			r.request().method() === "PUT" &&
			r.url().endsWith(`/api/graphs/${E2E_GRAPH}/place`),
		{ timeout: 10_000 },
	);
	await page.goto(path);
	expect((await put).status()).toBe(204);
}

const section = (page: Page, title: string) =>
	page
		.locator("section")
		.filter({ has: page.getByRole("heading", { name: title }) });

let owner: APIRequestContext;
let boardId: string | undefined;

test.beforeAll(async () => {
	owner = await login(E2E_USER);
	await ensureUser(E2E_FRESH);
});

test.afterAll(async () => {
	if (boardId) await owner.delete(`/api/graphs/${E2E_GRAPH}/boards/${boardId}`);
	await owner.dispose();
});

test("Continue names the last place and goes back to it; a bare Graph opens there", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	try {
		await moveTo(page, `/g/${E2E_GRAPH}/model/guardrails`);

		await page.goto("/");
		await expect(
			page.getByRole("heading", { name: /^Welcome back, / }),
		).toBeVisible();
		const home = await homeOf(owner);
		expect(home.continue?.graph).toBe(E2E_GRAPH);
		expect(home.continue?.place.label).toMatch(/Guardrails/);
		await expect(
			page.getByText(home.continue?.place.label ?? "", { exact: true }).first(),
		).toBeVisible();
		await page.getByRole("button", { name: /^Continue/ }).click();
		await expect(page).toHaveURL(
			new RegExp(`/g/${E2E_GRAPH}/model/guardrails`),
		);

		await page.goto(`/g/${E2E_GRAPH}`);
		await expect(page).toHaveURL(
			new RegExp(`/g/${E2E_GRAPH}/model/guardrails`),
		);
	} finally {
		await moveTo(page, `/g/${E2E_GRAPH}/explore`);
	}
});

test("an opened board is under Recent boards and Home shows only what the engine returns", async ({
	page,
}) => {
	const counts = await (
		await owner.get(`/api/graphs/${E2E_GRAPH}/records/counts`)
	).json();
	const type = `${counts[0].model}.${counts[0].type}`;
	const made = await owner.post(`/api/graphs/${E2E_GRAPH}/boards`, {
		data: {
			title: `e2e-home-${Date.now()}`,
			world: "default",
			spec: {
				version: 1,
				rows: [
					{
						panels: [
							{
								id: "p1",
								kind: "table",
								title: type,
								source: {
									kind: "plan",
									plan: { start: { type, where: [] }, steps: [], limit: 5 },
								},
								options: {},
							},
						],
					},
				],
			},
		},
	});
	expect(made.ok(), `board → ${made.status()} ${await made.text()}`).toBe(true);
	const board = await made.json();
	boardId = board.id;

	await signIn(page, E2E_USER);
	try {
		const read = page.waitForResponse(
			(r) =>
				r.request().method() === "POST" &&
				r.url().includes(`/boards/${board.id}/read`),
		);
		await moveTo(page, `/g/${E2E_GRAPH}/explore/boards/${board.id}`);
		await read;

		const homeResponse = page.waitForResponse(
			(r) => r.url().endsWith("/api/me/home") && r.ok(),
		);
		await page.goto("/");
		const home: Home = await (await homeResponse).json();

		const boards = section(page, "Recent boards");
		await expect(boards.getByText(board.title)).toBeVisible();
		await expect(boards.getByRole("link")).toHaveCount(home.boards.length);
		expect(home.boards.map((b) => b.id)).toContain(board.id);

		const graphs = page.getByRole("region", { name: "Your Graphs" });
		await expect(graphs.getByRole("link")).toHaveCount(home.graphs.length);
		for (const g of home.graphs)
			await expect(graphs.getByText(g.name, { exact: true })).toBeVisible();
	} finally {
		await moveTo(page, `/g/${E2E_GRAPH}/explore`);
	}
});

test("a user with no place sees the first-login Home, not the returning one", async ({
	page,
}) => {
	const fresh = await login(E2E_FRESH);
	const home = await homeOf(fresh);
	await fresh.dispose();
	expect(home.returning).toBe(false);
	expect(home.continue).toBeNull();

	await signIn(page, E2E_FRESH);
	await page.goto("/");
	await expect(page.getByRole("heading", { name: /^Welcome, / })).toBeVisible();
	await expect(page.getByText("Continue where you left off")).toHaveCount(0);
	await expect(page.getByRole("heading", { name: "Open drafts" })).toHaveCount(
		0,
	);
	await expect(page.getByRole("region", { name: "Your Graphs" })).toBeVisible();
	await expect(
		page.getByText("The boards you open will be here."),
	).toBeVisible();
});

test("Your Graphs: Recent is the default, All lists every Graph, the filter reads All by name", async ({
	page,
}) => {
	const all: { name: string }[] = await (await owner.get("/api/graphs")).json();
	await signIn(page, E2E_USER);
	await page.goto("/");
	const graphs = page.getByRole("region", { name: "Your Graphs" });
	await expect(graphs.getByRole("tab", { name: "Recent" })).toHaveAttribute(
		"data-state",
		"active",
	);
	await graphs.getByRole("tab", { name: "All" }).click();
	for (const g of all)
		await expect(graphs.getByText(g.name, { exact: true })).toBeVisible();

	// Negative: a name nothing has shows the message, not an empty list.
	await graphs.getByRole("tab", { name: "Recent" }).click();
	await graphs.getByLabel("Find a Graph").fill("no-such-graph-zz");
	await expect(graphs.getByText(/No Graph is named like/)).toBeVisible();
	await expect(graphs.getByRole("tab", { name: "All" })).toHaveAttribute(
		"data-state",
		"active",
	);
});
