/**
 * A read panel's footer button **Read from** opens what answered it: the model
 * version the run read, the World, the guardrails and the query's shape.
 * The board the spec makes is removed afterwards.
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
let api: APIRequestContext;
let board = "";

test.beforeAll(async () => {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await (
		await anon.post("/api/auth/login", {
			data: { username: E2E_USER, password: E2E_PASSWORD },
		})
	).json();
	await anon.dispose();
	api = await request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${login.access_token}` },
	});
	const r = await api.post(`/api/graphs/${E2E_GRAPH}/boards`, {
		data: {
			title: "e2e provenance",
			world: "default",
			spec: {
				version: 1,
				rows: [
					{
						panels: [
							{
								id: "canvas",
								kind: "canvas",
								title: "canvas · airports",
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
	expect(r.ok(), await r.text()).toBe(true);
	board = (await r.json()).id;
});

test.afterAll(async () => {
	if (board) await api.delete(`/api/graphs/${E2E_GRAPH}/boards/${board}`);
	await api.dispose();
});

test("Read from names the model version, the query and that values are not kept", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${board}`);
	await page.getByRole("button", { name: "Read from" }).click();
	const dialog = page.getByRole("dialog", { name: "Read from" });
	await expect(dialog).toBeVisible();
	await expect(dialog.getByText("Model", { exact: true })).toBeVisible();
	await expect(dialog.getByText(/\bv\d+\b/).first()).toBeVisible();
	await expect(dialog.getByText("Query", { exact: true })).toBeVisible();
	await expect(dialog.locator("pre")).not.toBeEmpty();
	await expect(
		dialog.getByText("Values are never kept in the log."),
	).toBeVisible();
});
