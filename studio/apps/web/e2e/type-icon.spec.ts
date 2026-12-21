/**
 * A node type's icon and a model's colour on the shared airways Graph, both set where they are
 * named and applied at once, outside the draft: the icon before *airport*'s name on its page
 * picks the plane and *Use the hexagon* clears it; the dot before *AirRoutes* picks another
 * colour. Each leaves the Graph as it found it (the icon cleared, the colour put back).
 */
import { expect, test } from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";
import { signIn } from "./users";

const API = "http://localhost:8200";
const MODEL = "AirRoutes";

/** The engine as `e2e`: a call, and airport's lineage key and the model's colour as they are now. */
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
	const model = (await (await fetch(at, { headers })).json()) as {
		hue: number;
		active_version: { node_types: { key: string; name: string }[] };
	};
	const airport = model.active_version.node_types.find(
		(t) => t.name === "airport",
	);
	if (!airport) throw new Error(`${MODEL} has no airport type`);
	return {
		hue: model.hue,
		clearIcon: () =>
			fetch(`${at}/types/${airport.key}/icon`, { method: "DELETE", headers }),
		setHue: (hue: number) =>
			fetch(at, { method: "PATCH", headers, body: JSON.stringify({ hue }) }),
	};
}

test("a type's icon is set and cleared on its page, at once and outside the draft", async ({
	page,
}) => {
	const api = await engine();
	await api.clearIcon();
	try {
		await signIn(page, E2E_USER);
		await page.goto(`/g/${E2E_GRAPH}/model/models/${MODEL}?tab=types`);
		await page
			.getByRole("link", { name: /^airport/ })
			.first()
			.click();

		await page
			.getByRole("button", { name: "Icon of airport: none. Change it" })
			.click();
		await page.getByRole("option", { name: "plane" }).click();
		await expect(
			page.getByRole("button", { name: "Icon of airport: plane. Change it" }),
		).toBeVisible();
		await page.reload();
		await page
			.getByRole("button", { name: "Icon of airport: plane. Change it" })
			.click();
		await page.getByRole("button", { name: "Use the hexagon" }).click();
		await expect(
			page.getByRole("button", { name: "Icon of airport: none. Change it" }),
		).toBeVisible();
	} finally {
		await api.clearIcon();
	}
});

test("a model's colour is changed from the dot before its name", async ({
	page,
}) => {
	const api = await engine();
	const next = (api.hue % 8) + 1;
	try {
		await signIn(page, E2E_USER);
		await page.goto(`/g/${E2E_GRAPH}/model/models/${MODEL}`);
		await page
			.getByRole("button", {
				name: `Colour of ${MODEL}: colour ${api.hue}. Change it`,
			})
			.click();
		await page
			.getByRole("radio", { name: new RegExp(`^Colour ${next}\\b`) })
			.click();
		await expect(
			page.getByRole("button", {
				name: `Colour of ${MODEL}: colour ${next}. Change it`,
			}),
		).toBeVisible();
	} finally {
		await api.setHue(api.hue);
	}
});
