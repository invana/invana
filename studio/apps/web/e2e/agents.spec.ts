import { expect, type Page, test } from "@playwright/test";
import { E2E_GRAPH, E2E_PASSWORD, E2E_USER } from "./account";

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).not.toHaveURL(/sign-in/);
}

/** Delete from the agent's page, then check the agent is gone. */
async function deleteAgent(page: Page, agentUrl: string) {
	await page.goto(agentUrl);
	await page.getByRole("button", { name: "Delete" }).click();
	await page
		.getByRole("alertdialog")
		.getByRole("button", { name: "Delete" })
		.click();
	await expect(page).toHaveURL(/\/agents$/);
}

async function newAgent(page: Page, name: string) {
	await page.getByRole("button", { name: "New agent" }).click();
	const dialog = page.getByRole("dialog", { name: "New agent" });
	await dialog.getByLabel("Name").fill(name);
	return dialog;
}

test("make an agent, attach its job, run it, read the run's trace and open a step", async ({
	page,
}) => {
	test.setTimeout(240_000);
	const name = `e2e-agent-${Date.now()}`;
	await signIn(page);

	await page.goto("/agents");
	await expect(page.getByRole("heading", { name: "Agents" })).toBeVisible();
	// Four built-ins, one per product, first.
	await expect(page.getByText("built in", { exact: true })).toHaveCount(4);

	// Create: the agent opens on its page, seeing nothing, Run it off.
	const dialog = await newAgent(page, name);
	await dialog.getByRole("button", { name: "Create agent" }).click();
	await expect(page).toHaveURL(/\/agents\/[^/]+$/);
	const agentUrl = page.url();
	await expect(page.getByText("sees nothing").first()).toBeVisible();
	const runIt = page.getByRole("button", { name: "Run it" });
	await expect(runIt).toBeDisabled();

	try {
		// Pick a policy for its job; a fresh sign-in may be asked for.
		await page
			.getByRole("region", { name: /Pick a policy/ })
			.or(page.locator("section").filter({ hasText: /Pick a policy/ }))
			.first()
			.getByRole("checkbox")
			.first()
			.click();
		const again = page.getByRole("dialog", {
			name: "Sign in again to continue",
		});
		if (await again.isVisible({ timeout: 2000 }).catch(() => false)) {
			await again.getByLabel(/Password/).fill(E2E_PASSWORD);
			await again.getByRole("button", { name: "Sign in and continue" }).click();
		}
		await expect(runIt).toBeEnabled();

		// Run it in the e2e Graph and read the run.
		await runIt.click();
		const run = page.getByRole("dialog", { name: /^Run / });
		await run.getByLabel("Graph").click();
		await page.getByRole("option", { name: E2E_GRAPH }).click();
		await run.getByRole("button", { name: "Run it" }).click();
		await expect(run.getByText("Finished")).toBeVisible({
			timeout: 120_000,
		});
		await run.getByRole("button", { name: "See its runs" }).click();

		await expect(page).toHaveURL(/\/agents\/runs/);
		await page
			.getByRole("row")
			.filter({ hasText: name })
			.first()
			.getByRole("link")
			.first()
			.click();
		await expect(page).toHaveURL(/\/agents\/runs\/[^/]+$/);
		await expect(page.getByText("This run")).toBeVisible();
		await expect(page.getByText(/^Steps · \d+/)).toBeVisible();
		await expect(page.getByText(/^Steps · [1-9]/)).toBeVisible();

		// Open the last step (the trace's question and answer rows are not steps): the panel docked beside the
		// trace names the step and what it was.
		await page
			.getByRole("button", {
				name: /^(?!question|answer).*· (succeeded|refused|failed)/,
			})
			.last()
			.click();
		const panel = page.getByRole("complementary", { name: "Step" });
		await expect(panel.getByText("Kind", { exact: true })).toBeVisible();
	} finally {
		await deleteAgent(page, agentUrl);
	}
});

test("an agent name that is taken is refused in the modal, which stays open", async ({
	page,
}) => {
	const name = `e2e-agent-dup-${Date.now()}`;
	await signIn(page);
	await page.goto("/agents");

	let dialog = await newAgent(page, name);
	await dialog.getByRole("button", { name: "Create agent" }).click();
	await expect(page).toHaveURL(/\/agents\/[^/]+$/);
	const agentUrl = page.url();

	try {
		await page.goto("/agents");
		dialog = await newAgent(page, name);
		await dialog.getByRole("button", { name: "Create agent" }).click();
		await expect(dialog.getByRole("alert")).toBeVisible();
		await expect(dialog).toBeVisible();
		await expect(page).toHaveURL(/\/agents$/);
	} finally {
		await deleteAgent(page, agentUrl);
	}
});
