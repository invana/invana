/**
 * Shared by the built-in assistant specs: the engine as `e2e`, signing in, the panel and a question asked in it.
 * The built-ins think with LM Studio (`ensureAirways` puts all four on it); a small LLM samples, so a spec asks
 * up to `TRIES` times.
 */
import {
	type APIRequestContext,
	type APIResponse,
	expect,
	type Locator,
	type Page,
	request,
} from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

const ENGINE = process.env.E2E_ENGINE_URL ?? "http://localhost:8200";
export const TRIES = 3;

/** The engine signed in as `e2e`. */
export async function engineAsE2e(): Promise<APIRequestContext> {
	const anon = await request.newContext({ baseURL: ENGINE });
	const login = await ok(
		anon.post("/api/auth/login", {
			data: { username: E2E_USER, password: E2E_PASSWORD },
		}),
	);
	await anon.dispose();
	return request.newContext({
		baseURL: ENGINE,
		extraHTTPHeaders: { authorization: `Bearer ${login.access_token}` },
	});
}

export async function ok(response: Promise<APIResponse>) {
	const r = await response;
	expect(r.ok(), `${r.url()} → ${r.status()} ${await r.text()}`).toBe(true);
	return r.status() === 204 ? null : r.json();
}

export async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
}

/** The panel: the innermost block holding both its New and its composer. */
export function panel(page: Page): Locator {
	return page
		.locator("div")
		.filter({ has: page.getByRole("button", { name: "New conversation" }) })
		.filter({ has: page.getByRole("textbox", { name: "Ask the assistant" }) })
		.last();
}

/** Open the panel on a new conversation with the route's built-in. */
export async function fresh(page: Page) {
	// The toggle says whether the panel is open (`aria-pressed`), so it is clicked only when shut, never to close one
	// that has not drawn yet.
	const toggle = page.getByRole("button", { name: "Assistant", exact: true });
	await expect(toggle).toBeEnabled();
	await expect(toggle).toHaveAttribute("aria-pressed", /true|false/);
	if ((await toggle.getAttribute("aria-pressed")) !== "true")
		await toggle.click();
	await page.getByRole("button", { name: "New conversation" }).click();
}

/** Ask, and wait for the answer to settle: Stop gone, or the turn held on an approval card (Stop stays then). */
export async function ask(page: Page, question: string) {
	await page.getByRole("textbox", { name: "Ask the assistant" }).fill(question);
	await page.keyboard.press("Enter");
	// A fast turn may settle before Stop is seen; the settled thread is what counts.
	await page
		.getByRole("button", { name: "Stop", exact: true })
		.waitFor({ timeout: 5_000 })
		.catch(() => undefined);
	const stop = page.getByRole("button", { name: "Stop", exact: true });
	const held = page.getByText("Waiting for you", { exact: true }).first();
	await expect
		.poll(async () => (await stop.count()) === 0 || (await held.isVisible()), {
			timeout: 120_000,
		})
		.toBe(true);
}

/** Fill a fresh sign-in the engine asks for, if the dialog appears. */
export async function maybeSignInAgain(page: Page) {
	const again = page.getByRole("dialog", { name: "Sign in again to continue" });
	if (await again.isVisible({ timeout: 2000 }).catch(() => false)) {
		await again.getByLabel(/Password/).fill(E2E_PASSWORD);
		await again.getByRole("button", { name: "Sign in and continue" }).click();
	}
}
