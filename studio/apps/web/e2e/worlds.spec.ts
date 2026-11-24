/**
 * Who may use a World, on a throwaway Graph over the test Neo4j
 * (`docker compose --profile test up -d`): a new World lists no one, so the
 * `e2e` analyst is refused it; an admin grants it to that person from the
 * World's card, and the analyst may then use it. The Graph and its connection
 * are removed afterwards.
 */
import {
	type APIRequestContext,
	expect,
	type Page,
	request,
	test,
} from "@playwright/test";
import { E2E_ADMIN, E2E_PASSWORD, E2E_USER } from "./account";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const GRAPH = `e2e-worlds-${Date.now()}`;
const WORLD = "e2e-ports";

let admin: APIRequestContext;
let analyst: APIRequestContext;
let connectionId = "";

async function signedIn(username: string): Promise<APIRequestContext> {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await anon.post("/api/auth/login", {
		data: { username, password: E2E_PASSWORD },
	});
	expect(login.ok()).toBe(true);
	const { access_token } = await login.json();
	await anon.dispose();
	return request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${access_token}` },
	});
}

async function ok(response: Promise<import("@playwright/test").APIResponse>) {
	const r = await response;
	expect(r.ok(), `${r.url()} → ${r.status()} ${await r.text()}`).toBe(true);
	return r.status() === 204 ? null : r.json();
}

async function signIn(page: Page, username: string) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(username);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: username }).waitFor();
}

test.beforeAll(async () => {
	admin = await signedIn(E2E_ADMIN);
	analyst = await signedIn(E2E_USER);
	const connection = await ok(
		admin.post("/api/connections", {
			data: {
				name: GRAPH,
				kind: "neo4j",
				config: { uri: "bolt://localhost:7688", password: "testpassword" },
			},
		}),
	);
	connectionId = connection.id;
	await ok(
		admin.post("/api/graphs", {
			data: { name: GRAPH, connection_id: connectionId },
		}),
	);
	await ok(
		admin.post(`/api/graphs/${GRAPH}/worlds`, { data: { name: WORLD } }),
	);
});

test.afterAll(async () => {
	await ok(admin.delete(`/api/graphs/${GRAPH}`));
	await ok(admin.delete(`/api/connections/${connectionId}`));
	await admin.dispose();
	await analyst.dispose();
});

test("an admin grants a World to a person, who is refused it until then", async ({
	page,
}) => {
	const world = `/api/graphs/${GRAPH}/worlds/${WORLD}`;
	const before = await analyst.get(world);
	expect(before.status()).toBe(403);
	expect((await before.json()).code).toBe("world.denied");

	await signIn(page, E2E_ADMIN);
	await page.goto(`/g/${GRAPH}/model/worlds/default`);
	const defaults = page.getByRole("region", { name: "World default" });
	await expect(defaults).toContainText("Analysts, Modellers, Admins");
	await defaults.getByRole("link", { name: WORLD }).click();

	const card = page.getByRole("region", { name: `World ${WORLD}` });
	await expect(card).toContainText("Admins");
	await card.getByRole("button", { name: "Who may use it" }).click();
	const dialog = page.getByRole("dialog");
	await expect(dialog.getByLabel("Admin")).toBeDisabled();
	await dialog.getByLabel("Add a person").fill(E2E_USER);
	await dialog
		.getByRole("list", { name: "People found" })
		.getByRole("button", { name: `${E2E_USER} · analyst` })
		.click();
	await dialog.getByRole("button", { name: "Save who may use it" }).click();
	await expect(dialog).toBeHidden();
	await expect(card).toContainText("Admins · 1 person");

	const after = await analyst.get(world);
	expect(after.status()).toBe(200);
});
