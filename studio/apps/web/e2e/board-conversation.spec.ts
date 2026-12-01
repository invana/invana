/**
 * One conversation per board on the dev Graph: a board drawn by hand opens an
 * empty conversation, never the previous board's; the first question links the
 * conversation to the board and switching tabs brings it back; Fork opens a
 * `… · fork` board whose conversation shows the parent's turns, then a
 * separator that links back to the parent. The boards the spec makes are
 * deleted afterwards. The question needs an LLM in use (`E2E_ASSISTANT_LLM`).
 */
import { expect, type Page, test } from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";
import { E2E_ASSISTANT_LLM } from "./airways";

const QUESTION = "How many airports are on this board?";
const TRIES = 3;

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();
}

/** Draw the node type `type` from the left; the new board opens. */
async function draw(page: Page, type: string) {
	const before = page.url();
	await page.getByRole("button", { name: new RegExp(`^${type} `) }).click();
	await expect(page).toHaveURL(/\/explore\/boards\//);
	await expect(page).not.toHaveURL(before);
	return page.url().match(/\/boards\/([^/?]+)/)?.[1] as string;
}

/** Delete the open board from its ⋯ menu. */
async function remove(page: Page) {
	await page.getByRole("button", { name: "Board menu" }).click();
	await page.getByText("Delete board", { exact: true }).click();
	const dialog = page.getByRole("alertdialog");
	await dialog.getByRole("button", { name: "Delete board" }).click();
	await expect(dialog).toBeHidden();
}

async function ask(page: Page, question: string) {
	await page.getByRole("textbox", { name: "Ask the assistant" }).fill(question);
	await page.keyboard.press("Enter");
	await page
		.getByRole("button", { name: "Stop", exact: true })
		.waitFor({ timeout: 5_000 })
		.catch(() => undefined);
	await expect(
		page.getByRole("button", { name: "Stop", exact: true }),
	).toBeHidden({ timeout: 120_000 });
}

test("a board keeps its own conversation, and a fork shows where it left off", async ({
	page,
}) => {
	test.setTimeout(8 * 60_000);
	await signIn(page);
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	await expect(page.getByRole("button", { name: "Graph" })).toBeVisible();
	// The turn's bubble (the conversation's title repeats the text in a span).
	const question = page
		.locator("div")
		.and(page.getByText(QUESTION, { exact: true }));

	// 1. A board drawn by hand opens an empty conversation.
	await draw(page, "airport");
	const idA = page.url().match(/\/boards\/([^/?]+)/)?.[1];
	const titleA = "airport";
	if (
		!(await page
			.getByRole("textbox", { name: "Ask the assistant" })
			.isVisible())
	)
		await page.getByRole("button", { name: "Assistant" }).click();
	await expect(question).toHaveCount(0);

	// 2. The first question links the conversation to the board.
	const llm = page.getByRole("button", { name: "LLM" });
	if (await llm.isVisible()) {
		await llm.click();
		await page
			.getByRole("option", {
				name: new RegExp(`^(✓\\s*)?${E2E_ASSISTANT_LLM}`),
			})
			.click();
	}
	for (let i = 0; i < TRIES && !(await question.isVisible()); i++)
		await ask(page, QUESTION);
	await expect(question).toBeVisible();
	await expect(page).toHaveURL(new RegExp(`/boards/${idA}`));

	// 3. Another board starts empty: A's question is not shown.
	await draw(page, "country");
	await expect(question).toHaveCount(0);
	const idB = page.url().match(/\/boards\/([^/?]+)/)?.[1];
	expect(idB).not.toBe(idA);

	// 4. Back on A, its question is back.
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${idA}`);
	await expect(question).toBeVisible();

	// 5. Fork opens "<title> · fork" with the parent's turns and a separator.
	await page.getByRole("button", { name: "Board menu" }).click();
	await page.getByText("Fork", { exact: true }).click();
	await expect(page).not.toHaveURL(new RegExp(`/boards/${idA}`));
	const fork = page.url().match(/\/boards\/([^/?]+)/)?.[1];
	await expect(question).toBeVisible();
	const separator = page
		.getByRole("separator")
		.filter({ hasText: /Forked after turn 1 from/ });
	await expect(separator).toBeVisible();
	await expect(separator).toContainText(`from ${titleA}`);

	// 6. The parent link goes back to A.
	await separator.getByRole("button", { name: titleA }).click();
	await expect(page).toHaveURL(new RegExp(`/boards/${idA}`));

	// 7. From the panel: Fork from here under the answer, and Fork in its header.
	// Fork from here shows only while the answer is pointed at.
	await page.getByRole("button", { name: "Run report" }).first().hover();
	await page.getByRole("button", { name: "Fork from here" }).first().click();
	await expect(page).not.toHaveURL(new RegExp(`/boards/${idA}`));
	const here = page.url().match(/\/boards\/([^/?]+)/)?.[1];
	await expect(separator).toBeVisible();
	await page.goto(`/g/${E2E_GRAPH}/explore/boards/${idA}`);
	await expect(question).toBeVisible();
	await page.getByRole("button", { name: "Fork this conversation" }).click();
	await expect(page).not.toHaveURL(new RegExp(`/boards/${idA}`));
	const header = page.url().match(/\/boards\/([^/?]+)/)?.[1];
	await expect(separator).toBeVisible();

	// 8. Rename the fork from the board menu, in a modal.
	await page.getByRole("button", { name: "Board menu" }).click();
	await page.getByText("Rename", { exact: true }).click();
	const dialog = page.getByRole("dialog", { name: "Rename board" });
	await dialog.getByLabel("Title").fill("Renamed fork");
	await dialog.getByRole("button", { name: "Rename" }).click();
	await expect(dialog).toBeHidden();
	// The board's tab and breadcrumb name it; its header does not repeat it.
	await expect(page.getByRole("tab", { name: /Renamed fork/ })).toBeVisible();

	// 9. Clean up: the forks, B and A.
	for (const id of [fork, here, header, idB, idA]) {
		await page.goto(`/g/${E2E_GRAPH}/explore/boards/${id}`);
		await remove(page);
	}
});
