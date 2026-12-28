/** Access › Activity › Events: its filters reach every step of the person's runs. */
import { execFileSync } from "node:child_process";
import { expect, type Page, test } from "@playwright/test";
import { E2E_USER } from "./account";
import { signIn } from "./users";

const engine = new URL("../../../../engine", import.meta.url).pathname;
const seed = new URL("./seed_activity.py", import.meta.url).pathname;

const run = (...args: string[]) =>
	execFileSync("uv", ["run", "python", seed, ...args], {
		cwd: engine,
		stdio: "pipe",
	})
		.toString()
		.trim()
		.split("\n")
		.pop() ?? "";

let agent = "";

test.beforeAll(() => {
	agent = run();
});

test.afterAll(() => {
	run("clean");
});

/** A choice in an open menu or list, never the same words in the table behind it. */
const choice = (page: Page, name: string) =>
	page
		.getByRole("menuitemradio", { name, exact: true })
		.or(page.getByRole("option", { name, exact: true }));

test("the Field filter offers a field that is not among those carried most, and lists its step", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto("/access/activity/events?when=30d");

	await page.getByRole("button", { name: /^Field/ }).click();
	await expect(choice(page, "E2ECommon.Record.f0")).toBeVisible();
	await choice(page, "E2ERare.Record.field").click();

	await expect(page.getByText("1 event in 0 runs")).toBeVisible();
});

test("a period longer than 30 days lists a step from 60 days ago", async ({
	page,
}) => {
	await signIn(page, E2E_USER);
	await page.goto(`/access/activity/events?agent=${agent}`);
	const old = page.getByRole("row", { name: /E2EOld\.Record\.kept/ });
	const when = page.getByRole("combobox", { name: "When" });

	await when.click();
	await expect(page.getByRole("option", { name: "30 days" })).toBeVisible();
	const longer = (await page.getByRole("option").allTextContents()).filter(
		(name) => !["Today", "7 days", "30 days"].includes(name),
	);
	await page.keyboard.press("Escape");
	expect(longer, "periods past 30 days").not.toEqual([]);

	let listed = false;
	for (const name of longer) {
		await when.click();
		await page.getByRole("option", { name, exact: true }).click();
		listed = await old
			.waitFor({ timeout: 5000 })
			.then(() => true)
			.catch(() => false);
		if (listed) break;
	}
	expect(listed, "the 60-day-old step is listed").toBe(true);
});
