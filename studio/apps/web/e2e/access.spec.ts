import { expect, type Page, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

async function signIn(page: Page) {
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await expect(page).not.toHaveURL(/sign-in/);
}

/** Fill a fresh sign-in the engine asks for, if the dialog appears. */
async function maybeSignInAgain(page: Page) {
	const again = page.getByRole("dialog", { name: "Sign in again to continue" });
	if (await again.isVisible({ timeout: 2000 }).catch(() => false)) {
		await again.getByLabel(/Password/).fill(E2E_PASSWORD);
		await again.getByRole("button", { name: "Sign in and continue" }).click();
	}
}

async function confirmDelete(page: Page) {
	await page.getByRole("button", { name: "Delete" }).click();
	await page
		.getByRole("alertdialog")
		.getByRole("button", { name: "Delete" })
		.click();
}

test("make a policy from an agent's instructions, give it as the job, check what it gets; attached policy cannot be deleted", async ({
	page,
}) => {
	test.setTimeout(180_000);
	const agentName = `e2e-access-agent-${Date.now()}`;
	const policyName = `e2e-policy-${Date.now()}`;
	await signIn(page);

	// An agent to give the job to.
	await page.goto("/agents");
	await page.getByRole("button", { name: "New agent" }).click();
	const dialog = page.getByRole("dialog", { name: "New agent" });
	await dialog.getByLabel("Name").fill(agentName);
	await dialog.getByRole("button", { name: "Create agent" }).click();
	await expect(page).toHaveURL(/\/agents\/[^/]+$/);
	const agentUrl = page.url();
	const agentId = agentUrl.split("/").pop() ?? "";
	let policyUrl = "";

	try {
		// The product menu reaches Access, which opens on the Overview; Policies is one nav item away.
		await page.goto("/access");
		await expect(page).toHaveURL(/\/access$/);
		await expect(page.getByRole("heading", { name: "Access" })).toBeVisible();
		await page.goto("/access/policies");
		await expect(page.getByRole("heading", { name: "Policies" })).toBeVisible();

		// The wizard, walked step by step, then created and attached.
		await page.goto(`/access/policies/new?agent=${agentId}`);
		for (const step of ["Models", "Files", "Tools"]) {
			await expect(page.getByText(step, { exact: true }).first()).toBeVisible();
			await page.getByRole("button", { name: "Next" }).click();
		}
		await page.getByLabel("Name", { exact: true }).fill(policyName);
		await page.getByRole("button", { name: "Create and attach" }).click();
		await maybeSignInAgain(page);
		await expect(page).toHaveURL(/\/access\/policies\/[^/?]+$/);
		policyUrl = page.url();

		// Its tabs open.
		for (const tab of ["Files", "Tools", "Attached to", "Models"]) {
			await page.getByRole("tab", { name: new RegExp(`^${tab}`) }).click();
		}
		await page.getByRole("tab", { name: /^Attached to/ }).click();
		await expect(page.getByText("As a job", { exact: true })).toBeVisible();
		await expect(page.getByText(agentName).first()).toBeVisible();

		// Negative: attached, so Delete names what uses it and stays off.
		await page.getByRole("button", { name: "Delete" }).click();
		const blocked = page.getByRole("alertdialog");
		await expect(blocked.getByText(agentName)).toBeVisible();
		await expect(
			blocked.getByRole("button", { name: "Delete" }),
		).toBeDisabled();
		await blocked.getByRole("button", { name: "Cancel" }).click();
		await expect(blocked).toHaveCount(0);

		// It is listed on Policies.
		await page.goto("/access/policies");
		await expect(page.getByText(policyName).first()).toBeVisible();

		// The agent's Access tab shows the job and Run it is enabled.
		await page.goto(agentUrl);
		await page.getByRole("tab", { name: /Access/ }).click();
		await expect(page.getByText(policyName).first()).toBeVisible();
		await expect(page.getByRole("button", { name: "Run it" })).toBeEnabled();

		// Check access: three sections, no error.
		await page.goto(`/access/check?agent=${agentId}`);
		await expect(
			page.getByRole("heading", { name: "Check access" }),
		).toBeVisible();
		await expect(page.getByRole("alert")).toHaveCount(0);
		const sections = page.getByText(/^(Models|Files|Tools)$/);
		await expect(sections.first()).toBeVisible();
	} finally {
		await page.goto(agentUrl);
		await confirmDelete(page);
		await expect(page).toHaveURL(/\/agents$/);
		if (policyUrl) {
			await page.goto(policyUrl);
			await confirmDelete(page);
			await maybeSignInAgain(page);
			await expect(page).toHaveURL(/\/access\/policies$/);
		}
	}
});

test("the activity pages load without an error", async ({ page }) => {
	await signIn(page);
	const loaded: [string, RegExp][] = [
		["/access/activity", /Sent by hour|No steps/],
		["/access/activity/events", /No events|Events/],
	];
	for (const [path, shown] of loaded) {
		await page.goto(path);
		await expect(page.getByRole("main")).toContainText(shown);
		await expect(page.getByRole("alert")).toHaveCount(0);
	}
});

test("the Overview map shows agents, and an agent node opens its card", async ({
	page,
}) => {
	await signIn(page);
	await page.goto("/access");
	await expect(page.getByRole("heading", { name: "Access" })).toBeVisible();
	const show = page
		.getByRole("radiogroup", { name: "Show" })
		.or(page.getByLabel("Show", { exact: true }));
	for (const chip of ["All", "Writes", "Cloud", "Sees nothing", "Blocked"]) {
		await expect(show.getByText(chip, { exact: true })).toBeVisible();
	}
	const map = page.getByRole("region", { name: "Access map" });
	const canvas = map.locator("canvas").first();
	await expect(canvas).toBeVisible();
	await expect(page.getByRole("alert")).toHaveCount(0);

	// Nodes are drawn, not DOM: probe down the leftmost lane (agents) until a card opens.
	const box = await canvas.boundingBox();
	if (!box) throw new Error("the map canvas has no box");
	const card = page
		.locator("aside")
		.getByRole("link", { name: "Check access" });
	await page.waitForTimeout(2000); // the layout settles
	outer: for (const x of [0.08, 0.1, 0.12, 0.14, 0.06, 0.16]) {
		for (let y = 0.1; y <= 0.9; y += 0.04) {
			await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
			if (await card.isVisible()) break outer;
		}
	}
	await expect(card).toBeVisible();

	// Negative: a chip that may match no agent shows the map or the empty state, never an error.
	await show.getByText("Blocked", { exact: true }).click();
	await expect(page).toHaveURL(/show=blocked/);
	await expect(page.getByText("Nothing here").or(map)).toBeVisible();
	await expect(page.getByRole("alert")).toHaveCount(0);
});
