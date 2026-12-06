/**
 * The assistant, thinking with an LLM in use that
 * takes tools — LM Studio's `qwen/qwen3.6-35b-a3b` unless `E2E_ASSISTANT_LLM`
 * names another. A person adds airport as context, asks for a property and
 * accepts it into the draft (on the shared `e2e-airways` Graph, the one the
 * LLM's cap policy covers; the draft is discarded afterwards, so its published
 * model never changes); asks for the Irish airports of it and applies the
 * filters to Records. A small LLM samples, so each
 * question is asked up to three times.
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
const MODEL = "AirRoutes";
const TRIES = 3;

let api: APIRequestContext;

async function ok(response: Promise<import("@playwright/test").APIResponse>) {
	const r = await response;
	expect(r.ok(), `${r.url()} → ${r.status()} ${await r.text()}`).toBe(true);
	return r.status() === 204 ? null : r.json();
}

/** Throw away the draft the accept test opens, so the shared Graph's published model is never changed. */
async function discardDraft() {
	const model = `/api/graphs/${E2E_GRAPH}/models/${MODEL}`;
	if ((await ok(api.get(model))).draft) await ok(api.delete(`${model}/draft`));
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
	await discardDraft();
});

test.afterEach(async () => {
	await discardDraft();
});

test.afterAll(async () => {
	await api.dispose();
});

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
}

/** Open the assistant on a new conversation; the route's built-in runs on the LLM under test. */
async function fresh(page: Page) {
	const panel = page.getByRole("button", { name: "New conversation" });
	if (!(await panel.isVisible()))
		await page.getByRole("button", { name: "Assistant", exact: true }).click();
	await panel.click();
}

/** Ask, and wait for the answer to settle. */
async function ask(page: Page, question: string) {
	await page.getByRole("textbox", { name: "Ask the assistant" }).fill(question);
	await page.keyboard.press("Enter");
	// A fast turn may settle before Stop is seen; the settled thread is what counts.
	await page
		.getByRole("button", { name: "Stop", exact: true })
		.waitFor({ timeout: 5_000 })
		.catch(() => undefined);
	await expect(
		page.getByRole("button", { name: "Stop", exact: true }),
	).toBeHidden({ timeout: 120_000 });
}

test("a person adds airport as context, asks for a property and accepts it into the draft", async ({
	page,
}) => {
	test.setTimeout(8 * 60_000);
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/model/models/${MODEL}?tab=types`);
	await page
		.getByRole("link", { name: "airport", exact: true })
		.first()
		.click();
	await page.getByRole("button", { name: "Add to assistant" }).click();
	await expect(
		page.getByRole("button", { name: `Remove ${MODEL}.airport` }),
	).toBeVisible();
	// The type's wide table must not push the panel off screen.
	await expect(
		page.getByRole("textbox", { name: "Ask the assistant" }),
	).toBeInViewport({ ratio: 1 });

	const accept = page.getByRole("button", {
		name: `Accept ${MODEL}.airport.iata`,
	});
	for (let i = 0; i < TRIES && !(await accept.isVisible()); i++) {
		await fresh(page);
		await ask(
			page,
			`Propose adding a string property named iata to the airport type of the ${MODEL} model. Call the propose tool with one property.add step.`,
		);
	}
	await accept.click();

	await expect(page.getByText("accepted", { exact: true })).toBeVisible();
	const iata = page.getByRole("row", { name: /^iata/ });
	await expect(iata).toBeVisible();
	await expect(iata).toContainText("added");
});

test("a person asks for the Irish airports and applies the filters to Records", async ({
	page,
}) => {
	test.setTimeout(8 * 60_000);
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/model`);

	const apply = page.getByRole("button", { name: "Apply to Records" });
	for (let i = 0; i < TRIES && !(await apply.isVisible()); i++) {
		await fresh(page);
		await ask(
			page,
			`Which airports in the AirRoutes model have country equal to IE? Call find_records with model AirRoutes, type airport, where country = IE.`,
		);
	}
	await apply.click();

	await expect(page).toHaveURL(
		/\/records\/AirRoutes\/airport\?.*where=country%3AIE/,
	);
	await expect(page.getByText("Filters from the assistant")).toBeVisible();
	await expect(
		page.getByRole("cell", { name: "DUB", exact: true }),
	).toBeVisible();
	await expect(
		page.getByRole("cell", { name: "SNN", exact: true }),
	).toBeVisible();
	// The airways data holds many countries; none but Ireland's may remain.
	await expect(
		page.getByRole("cell", { name: "FRA", exact: true }),
	).toHaveCount(0);
});
