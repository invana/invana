/**
 * The board's first edit opens the draft: on a published model with no draft, a type placed with
 * the node tool and named is staged in a new draft, and the page says the draft was opened (with
 * Undo), as every first change does. Leaves the Graph as it found it: the draft is discarded.
 */
import { expect, test } from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";
import { signIn } from "./users";

const API = "http://localhost:8200";
const MODEL = "AirRoutes";
const NAME = "Zzfirst";

async function engine() {
	const json = { "content-type": "application/json" };
	const login = await fetch(`${API}/api/auth/login`, {
		method: "POST",
		headers: json,
		body: JSON.stringify({ username: E2E_USER, password: E2E_PASSWORD }),
	});
	const { access_token } = (await login.json()) as { access_token: string };
	const headers = { ...json, authorization: `Bearer ${access_token}` };
	const at = `${API}/api/graphs/${E2E_GRAPH}/models/${MODEL}`;
	const model = async () =>
		(await (await fetch(at, { headers })).json()) as {
			draft: number | null;
			draft_version: { node_types: { name: string }[] } | null;
		};
	return {
		model,
		discard: () => fetch(`${at}/draft`, { method: "DELETE", headers }),
	};
}

test("a type placed on a published model's board opens its draft", async ({
	page,
}) => {
	const api = await engine();
	await api.discard(); // start from no draft
	try {
		await signIn(page, E2E_USER);
		await page.goto(`/g/${E2E_GRAPH}/model/models/${MODEL}`);
		await page.getByRole("button", { name: "Node type (N)" }).click();
		// An empty spot of the board, right of the cards.
		const board = page.locator("main").first();
		const box = await board.boundingBox();
		if (!box) throw new Error("no board");
		await page.mouse.click(box.x + box.width - 200, box.y + 200);

		const field = page.getByRole("textbox", { name: "Name the new type" });
		await field.fill(NAME);
		await field.press("Enter");

		await expect(page.getByText(/is published, so this opened/)).toBeVisible();
		await expect
			.poll(async () =>
				(await api.model()).draft_version?.node_types.some(
					(t) => t.name === NAME,
				),
			)
			.toBe(true);
	} finally {
		await api.discard();
	}
	expect((await api.model()).draft).toBeNull();
});
