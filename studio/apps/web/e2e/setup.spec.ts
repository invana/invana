/**
 * Setup: the engine's four steps (`GET /api/me/setup`) drawn as the Home card and the
 * header chip. The contract holds on any install; a throwaway Graph over the test
 * Neo4j (never read or written) walks the steps forward through the API; an analyst is
 * told whom to ask. Each caller's place pins which Graph the steps read. Every
 * Graph and connection the specs make is deleted afterwards.
 */
import {
	type APIRequestContext,
	expect,
	type Page,
	request,
	test,
} from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD } from "./account";
import { ensureUser, signIn } from "./users";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const OWNER = "e2e-setup";
const ANALYST = "e2e-setup-analyst";
const NEO4J = { uri: "bolt://localhost:7688", password: "testpassword" };
const stamp = Date.now();
const GRAPH = `e2e-setup-${stamp}`;
const MODEL = "Ports";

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

let admin: APIRequestContext;
let owner: APIRequestContext;
let analyst: APIRequestContext;
let connectionId: string | undefined;
let graphMade = false;

async function ok(res: Awaited<ReturnType<APIRequestContext["post"]>>) {
	expect(res.ok(), `${res.url()} → ${res.status()} ${await res.text()}`).toBe(
		true,
	);
	return res;
}

/** Pins the Graph the caller's steps read: their last place in it. */
async function readGraph(api: APIRequestContext) {
	await ok(
		await api.put(`/api/graphs/${GRAPH}/place`, {
			data: { area: "explore", section: "explore" },
		}),
	);
}

test.beforeAll(async () => {
	ensureUser(OWNER, "admin");
	ensureUser(ANALYST, "analyst");
	admin = await login(E2E_ADMIN);
	owner = await login(OWNER);
	analyst = await login(ANALYST);
});

test.afterAll(async () => {
	if (graphMade) await admin.delete(`/api/graphs/${GRAPH}`);
	if (connectionId) await admin.delete(`/api/connections/${connectionId}`);
	await Promise.all([admin.dispose(), owner.dispose(), analyst.dispose()]);
});

const title = (page: Page, n: number) =>
	page.getByText(`Get started · ${n} of 4`, { exact: true });
const step = (page: Page, name: string) =>
	page.locator("li").filter({ hasText: name });
const chip = (page: Page) =>
	page.getByRole("button", { name: "Setup", exact: true });

test("the setup contract is four steps in order for any caller", async () => {
	for (const api of [admin, owner, analyst]) {
		const res = await api.get("/api/me/setup");
		expect(res.status()).toBe(200);
		const body = await res.json();
		expect(body.total).toBe(4);
		expect(body.steps.map((s: { key: string }) => s.key)).toEqual([
			"connect",
			"model",
			"publish",
			"board",
		]);
		expect(body.done).toBe(
			body.steps.filter((s: { done: boolean }) => s.done).length,
		);
	}
});

test.describe
	.serial("a Graph walks the four steps", () => {
		test.beforeAll(async () => {
			const connection = await (
				await ok(
					await admin.post("/api/connections", {
						data: {
							name: `e2e-setup-db-${stamp}`,
							kind: "neo4j",
							config: NEO4J,
						},
					}),
				)
			).json();
			connectionId = (connection as { id: string }).id;
			await ok(
				await admin.post("/api/graphs", {
					data: { name: GRAPH, connection_id: connectionId },
				}),
			);
			graphMade = true;
			await readGraph(owner);
			await readGraph(analyst);
		});

		test("one of four: the model step is next, with its reason and one button", async ({
			page,
		}) => {
			await signIn(page, OWNER);
			await page.goto("/");
			await expect(title(page, 1)).toBeVisible();
			const next = page.locator('li[aria-current="step"]');
			await expect(next).toHaveCount(1);
			await expect(next).toContainText("Draft a model");
			await expect(next.getByRole("button")).toHaveCount(1);
			await expect(
				next.getByRole("button", { name: "Draft from the data" }),
			).toBeVisible();
			await expect(
				step(page, "Connect a database").first(),
			).not.toHaveAttribute("aria-current", "step");
		});

		test("the header chip reads Setup 1 of 4 and opens the four steps", async ({
			page,
		}) => {
			await signIn(page, OWNER);
			await page.goto(`/g/${GRAPH}/model`);
			await expect(chip(page)).toHaveText(/Setup 1 of 4/);
			await chip(page).click();
			const pop = page.locator("[data-radix-popper-content-wrapper]");
			for (const name of [
				"Connect a database",
				"Draft a model",
				"Publish it",
				"Ask a question",
			])
				await expect(pop.locator("li").filter({ hasText: name })).toBeVisible();
			await expect(pop.locator('li[aria-current="step"]')).toContainText(
				"Draft a model",
			);
		});

		test("an analyst is told whom to ask and gets no button", async ({
			page,
		}) => {
			await signIn(page, ANALYST);
			await page.goto("/");
			await expect(title(page, 1)).toBeVisible();
			await expect(
				page.getByText("Ask a modeller to draft a model"),
			).toBeVisible();
			await expect(
				page.getByRole("button", { name: "Draft from the data" }),
			).toHaveCount(0);
		});

		test("a published type moves the steps on, and a board clears the card and the chip", async ({
			page,
		}) => {
			const models = `/api/graphs/${GRAPH}/models`;
			await ok(await admin.post(models, { data: { name: MODEL } }));
			await ok(
				await admin.post(`${models}/${MODEL}/draft/node-types`, {
					data: {
						name: "Port",
						label: "E2eSetupPort",
						properties: [{ name: "code", key: true, required: true }],
					},
				}),
			);
			await signIn(page, OWNER);
			await page.goto("/");
			await expect(title(page, 2)).toBeVisible();
			await expect(
				page
					.locator('li[aria-current="step"]')
					.getByRole("button", { name: "Open the model" }),
			).toBeVisible();

			await ok(await admin.post(`${models}/${MODEL}/publish`, { data: {} }));
			await page.reload();
			await expect(title(page, 3)).toBeVisible();
			await expect(
				page
					.locator('li[aria-current="step"]')
					.getByRole("button", { name: "Open Explore" }),
			).toBeVisible();
			await expect(chip(page)).toHaveText(/Setup 3 of 4/);

			await ok(
				await admin.post(`/api/graphs/${GRAPH}/boards`, {
					data: {
						title: "Ports",
						spec: {
							rows: [
								{
									panels: [
										{
											id: "ports",
											kind: "table",
											title: "Ports",
											source: {
												kind: "plan",
												plan: { start: { type: `${MODEL}.Port` } },
											},
										},
									],
									height: 240,
								},
							],
						},
					},
				}),
			);
			await page.reload();
			await expect(
				page.getByRole("heading", { name: /^Welcome/ }),
			).toBeVisible();
			await expect(page.getByText(/^Get started/)).toHaveCount(0);
			await expect(chip(page)).toHaveCount(0);
			const body = await (await owner.get("/api/me/setup")).json();
			expect([body.graph, body.done]).toEqual([GRAPH, 4]);
		});
	});
