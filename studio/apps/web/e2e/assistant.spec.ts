/**
 * The assistant on a throwaway Graph over the test Neo4j
 * (`docker compose --profile test up -d`), thinking with an LLM in use that
 * takes tools — LM Studio's `qwen/qwen3.6-35b-a3b` unless `E2E_ASSISTANT_LLM`
 * names another. A person adds airport as context, asks for a property and
 * accepts it into the draft; asks for the Irish airports and applies the
 * filters to Records. A small LLM samples, so each question is asked up to
 * three times. The Graph, its connection, its nodes and its indexes are
 * removed afterwards.
 */
import { execFileSync } from "node:child_process";
import {
	type APIRequestContext,
	expect,
	type Page,
	request,
	test,
} from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";
import { E2E_ASSISTANT_LLM } from "./airways";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
const LLM = E2E_ASSISTANT_LLM;
const RUN = Date.now();
const GRAPH = `e2e-assistant-${RUN}`;
const MODEL = "Air";
const LABEL = "E2EAirport";
const TRIES = 3;

let api: APIRequestContext;
let connectionId = "";

function cypher(statement: string) {
	execFileSync(
		"docker",
		[
			"compose",
			"exec",
			"-T",
			"neo4j-test",
			"cypher-shell",
			"-u",
			"neo4j",
			"-p",
			"testpassword",
			statement,
		],
		{ cwd: new URL("../../../../", import.meta.url).pathname, stdio: "pipe" },
	);
}

async function ok(response: Promise<import("@playwright/test").APIResponse>) {
	const r = await response;
	expect(r.ok(), `${r.url()} → ${r.status()} ${await r.text()}`).toBe(true);
	return r.status() === 204 ? null : r.json();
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
	cypher(`MATCH (n:${LABEL}) DETACH DELETE n`);
	cypher(
		`CREATE (:${LABEL} {code: 'DUB', country: 'IE'}), (:${LABEL} {code: 'SNN', country: 'IE'}), (:${LABEL} {code: 'FRA', country: 'DE'})`,
	);
	connectionId = (
		await ok(
			api.post("/api/connections", {
				data: {
					name: GRAPH,
					kind: "neo4j",
					config: { uri: "bolt://localhost:7688", password: "testpassword" },
				},
			}),
		)
	).id;
	await ok(
		api.post("/api/graphs", {
			data: { name: GRAPH, connection_id: connectionId },
		}),
	);
	const model = `/api/graphs/${GRAPH}/models/${MODEL}`;
	await ok(api.post(`/api/graphs/${GRAPH}/models`, { data: { name: MODEL } }));
	await ok(
		api.post(`${model}/draft/node-types`, {
			data: {
				name: "airport",
				label: LABEL,
				properties: [
					{ name: "code", key: true, required: true },
					{ name: "country" },
				],
			},
		}),
	);
	await ok(api.post(`${model}/publish`, { data: { note: "e2e" } }));
});

test.afterAll(async () => {
	const model = `/api/graphs/${GRAPH}/models/${MODEL}`;
	// Publish a version without the type, so its indexes leave the test Neo4j too.
	if (!(await ok(api.get(model))).draft) await ok(api.post(`${model}/draft`));
	const draft = await ok(api.get(model));
	for (const t of draft.draft_version.node_types)
		await ok(api.delete(`${model}/draft/node-types/${t.key}`));
	await ok(
		api.post(`${model}/publish`, {
			data: { note: "e2e", drop_undeclared: true },
		}),
	);
	cypher(`MATCH (n:${LABEL}) DETACH DELETE n`);
	await ok(api.delete(`/api/graphs/${GRAPH}`));
	await ok(api.delete(`/api/connections/${connectionId}`));
	await api.dispose();
});

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
}

/** Open the assistant on a new conversation with the LLM under test. */
async function fresh(page: Page) {
	const panel = page.getByRole("button", { name: "New conversation" });
	if (!(await panel.isVisible()))
		await page.getByRole("button", { name: "Assistant", exact: true }).click();
	await panel.click();
	await page.getByRole("button", { name: "LLM" }).click();
	await page
		.getByRole("option", { name: new RegExp(`^(✓\\s*)?${LLM}`) })
		.click();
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
	await page.goto(`/g/${GRAPH}/model/models/${MODEL}?tab=types`);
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
	await page.goto(`/g/${GRAPH}/model`);

	const apply = page.getByRole("button", { name: "Apply to Records" });
	for (let i = 0; i < TRIES && !(await apply.isVisible()); i++) {
		await fresh(page);
		await ask(
			page,
			`Which airports in the ${MODEL} model have country equal to IE? Call find_records with where country = IE.`,
		);
	}
	await apply.click();

	await expect(page).toHaveURL(/\/records\/Air\/airport\?.*where=country%3AIE/);
	await expect(page.getByText("Filters from the assistant")).toBeVisible();
	await expect(
		page.getByRole("cell", { name: "DUB", exact: true }),
	).toBeVisible();
	await expect(
		page.getByRole("cell", { name: "SNN", exact: true }),
	).toBeVisible();
	await expect(
		page.getByRole("cell", { name: "FRA", exact: true }),
	).toHaveCount(0);
});
