/**
 * Raise a cap from Check access: who gains is shown first, and nothing changes until that list is confirmed.
 *
 * | Test | Shows |
 * |---|---|
 * | the list | every destination of the cap, what each agent gains or why it gains nothing; Cancel changes nothing, Raise makes the path Read |
 * | a changed list | an agent that starts sending there meanwhile: nothing is saved, the new list marks it, the second Raise saves |
 * | no list | while it loads or when it fails, nothing can be raised; a failed count does not stop a raise |
 * | not offered | the starter and another None each say why there is no Raise |
 *
 * `seed_raise.py` makes the store, connections, agents, policies and refused runs, and takes them away.
 */
import { execFileSync } from "node:child_process";
import {
	type APIRequestContext,
	expect,
	type Page,
	test,
} from "@playwright/test";
import { E2E_PASSWORD } from "./account";
import { engineAsE2e, ok, signIn } from "./panel";

const CAP = "e2e Cloud safe";
const SHEETS = "cases/**/charge-sheet.pdf";

let api: APIRequestContext;

type Named = { id: string; name: string };
type Policy = Named & {
	builtin: boolean;
	paths: { connection_id: string; path: string; access: string }[];
};

function seed(act: "seed" | "join" | "clean") {
	const script = new URL("./seed_raise.py", import.meta.url).pathname;
	const engine = new URL("../../../../engine", import.meta.url).pathname;
	execFileSync("uv", ["run", "python", script, act], {
		cwd: engine,
		stdio: "pipe",
	});
}

const find = async <T extends Named>(url: string, name: string): Promise<T> => {
	const all: T[] = await ok(api.get(url));
	const found = all.find((x) => x.name === name);
	if (!found) throw new Error(`No ${name} at ${url}`);
	return found;
};
const cap = () => find<Policy>("/api/policies", CAP);
const access = async () =>
	(await cap()).paths.find((p) => p.path === SHEETS)?.access;

/** Check access on the refused agent, and its banner. */
async function check(page: Page) {
	const agent = await find("/api/agents", "e2e-summariser");
	await page.goto(`/access/check?agent=${agent.id}`);
	const banner = page
		.getByRole("alert")
		.filter({ hasText: "This agent can't do its job here." });
	await expect(banner).toBeVisible();
	return banner;
}

async function open(page: Page) {
	const banner = await check(page);
	await banner.getByRole("button", { name: `Raise ${CAP}…` }).click();
	const dialog = page.getByRole("dialog", { name: `Raise ${CAP}?` });
	await expect(dialog).toBeVisible();
	return dialog;
}

test.beforeEach(async ({ page }) => {
	seed("seed");
	api = await engineAsE2e();
	await signIn(page);
});

test.afterEach(async () => {
	await api.dispose();
	seed("clean");
});

test("who gains is listed first; Cancel changes nothing, and Raise makes the path Read", async ({
	page,
}) => {
	const dialog = await open(page);
	await expect(dialog).toContainText(
		`${CAP} caps e2e-anthropic, e2e-slack and e2e-tavily. Raising it raises it for all three.`,
	);
	await expect(dialog).toContainText(`${SHEETS}None → Read`);
	const row = (agent: string) =>
		dialog.getByRole("row").filter({ hasText: agent });
	await expect(row("e2e-summariser")).toContainText("5 files: what it needs");
	await expect(row("e2e-assistant").first()).toContainText(
		"5 files: its job reads cases/**, so it gains them too",
	);
	await expect(row("e2e-assistant").nth(1)).toContainText(
		"tool calls after reading one of 5 files",
	);
	await expect(row("e2e-reminder")).toContainText(
		"nothing: its job reads no files",
	);
	await expect(dialog.getByRole("cell", { name: /e2e-tavily/ })).toBeVisible();
	await expect(row("e2e-digest")).toHaveCount(0);
	await expect(dialog).toContainText(
		"You signed in within the last 5 minutes, so no fresh sign-in.",
	);

	const history = async () =>
		(await ok(api.get(`/api/policies/${(await cap()).id}/history`))).length;
	const before = await history();
	await dialog.getByRole("button", { name: "Cancel" }).click();
	await expect(dialog).toHaveCount(0);
	expect([await access(), await history()]).toEqual(["none", before]);

	const again = await open(page);
	await again.getByRole("button", { name: `Raise ${CAP}` }).click();
	await expect(again).toHaveCount(0);
	expect([await access(), await history()]).toEqual(["read", before + 1]);
	await expect(
		page.getByText(`There is nothing to raise in ${CAP}`),
	).toBeVisible();
});

test("an agent that starts sending there meanwhile is shown, and must be confirmed", async ({
	page,
}) => {
	// The engine says a sign-in is due once: the password typed in the dialog is that sign-in.
	await page.route("**/impact?*", async (route) => {
		const answer = await route.fetch();
		await route.fulfill({ json: { ...(await answer.json()), fresh: true } });
	});
	const dialog = await open(page);
	await expect(dialog).toContainText("5 files: what it needs");
	await dialog.getByLabel("Your password", { exact: true }).fill(E2E_PASSWORD);
	seed("join");
	await page.unroute("**/impact?*");

	const raise = dialog.getByRole("button", { name: `Raise ${CAP}` });
	await raise.click();
	await expect(dialog.getByRole("alert")).toContainText(
		"Who gains has changed since you looked, so nothing was raised. e2e-digest now sends to e2e-anthropic too.",
	);
	const joined = dialog.getByRole("row").filter({ hasText: "e2e-digest" });
	await expect(joined).toContainText("new since you looked");
	await expect(joined).toContainText(
		"2 files: its job reads only cases/2026/**",
	);
	await expect(dialog.getByLabel("Your password", { exact: true })).toHaveCount(
		0,
	);
	expect(await access()).toBe("none");

	await raise.click();
	await expect(dialog).toHaveCount(0);
	expect(await access()).toBe("read");
});

test("nothing can be raised without the list; a count that failed does not stop it", async ({
	page,
}) => {
	let answer: () => void = () => undefined;
	const held = new Promise<void>((resolve) => {
		answer = resolve;
	});
	await page.route("**/impact?*", async (route) => {
		await held;
		await route.fulfill({ status: 503, json: { detail: "Not now." } });
	});
	const dialog = await open(page);
	const raise = dialog.getByRole("button", { name: `Raise ${CAP}` });
	await expect(dialog).toContainText("Loading who gains what…");
	await expect(raise).toBeDisabled();
	answer();
	await expect(dialog).toContainText(
		`Who gains what could not be loaded, so ${CAP} can't be raised. Nothing has changed.`,
	);
	await expect(raise).toHaveCount(0);
	expect(await access()).toBe("none");

	await page.unroute("**/impact?*");
	const store = await find("/api/connections", "e2e-case-store");
	await ok(
		api.patch(`/api/connections/${store.id}`, {
			data: { config: { bucket: "no-such-bucket" } },
		}),
	);
	await dialog.getByRole("button", { name: "Retry" }).click();
	await expect(dialog).toContainText("files, not counted: what it needs");
	await expect(dialog).toContainText(
		"e2e-case-store could not be listed, so the files each agent gains could not be counted.",
	);
	await raise.click();
	await expect(dialog).toHaveCount(0);
	expect(await access()).toBe("read");
});

test("a cap that can't be raised, or would open nothing, says why instead", async ({
	page,
}) => {
	const policy = await cap();
	const files = policy.paths[0]?.connection_id ?? "";
	const put = (paths: Record<string, string>) =>
		ok(
			api.put(`/api/policies/${policy.id}`, {
				data: {
					name: CAP,
					paths: Object.entries(paths).map(([path, access]) => ({
						connection_id: files,
						path,
						access,
					})),
				},
			}),
		);
	const raise = page.getByRole("button", { name: /^Raise / });

	await put({
		"cases/**": "read",
		"cases/2026/**": "none",
		"cases/2025/**": "none",
	});
	await expect(await check(page)).toContainText(
		`Raising ${CAP} would not open it: ${CAP} keeps cases/2025/** and cases/2026/** at None, and None always wins.`,
	);
	await expect(raise).toHaveCount(0);

	const all: Policy[] = await ok(api.get("/api/policies"));
	const starter = all.find((p) => p.builtin);
	const llm = await find("/api/connections", "e2e-anthropic");
	await ok(
		api.post(`/api/policies/${starter?.id}/attachments`, {
			data: { connection_id: llm.id },
		}),
	);
	await expect(await check(page)).toContainText(
		`${starter?.name} can't be raised: it is the install's, and no one can change it.`,
	);
	await expect(raise).toHaveCount(0);
});

test("a cap changed under an open page is read again once, and the raise keeps the change", async ({
	page,
}) => {
	await check(page);
	const policy = await cap();
	const files = policy.paths[0]?.connection_id ?? "";
	const sealed = { connection_id: files, path: "cases/sealed/**" };
	await ok(
		api.put(`/api/policies/${policy.id}`, {
			data: {
				name: CAP,
				paths: [
					{ connection_id: files, path: SHEETS, access: "none" },
					{ ...sealed, access: "none" },
				],
			},
		}),
	);
	let asked = 0;
	page.on("request", (r) => {
		if (r.url().includes("/impact")) asked += 1;
	});
	await page.getByRole("button", { name: `Raise ${CAP}…` }).click();
	const dialog = page.getByRole("dialog", { name: `Raise ${CAP}?` });
	await expect(dialog).toContainText(
		`${CAP} had changed since this page loaded it.`,
	);
	await expect(dialog).toContainText("5 files: what it needs");
	// The old version, refused and tried once more; then the new one. More would be a loop.
	expect(asked).toBeLessThanOrEqual(3);
	await dialog.getByRole("button", { name: `Raise ${CAP}` }).click();
	await expect(dialog).toHaveCount(0);
	expect((await cap()).paths).toEqual(
		expect.arrayContaining([
			expect.objectContaining({ ...sealed, access: "none" }),
			expect.objectContaining({ path: SHEETS, access: "read" }),
		]),
	);
});
