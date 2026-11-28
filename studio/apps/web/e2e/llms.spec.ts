import { expect, test } from "@playwright/test";
import { E2E_PASSWORD, E2E_USER } from "./account";

const LLM = "qwen2.5:0.5b";

test("a person adds Ollama, switches its LLM on, tries it and sees its tokens on Usage", async ({
	page,
}) => {
	test.setTimeout(90_000); // the first answer loads the LLM into memory
	const name = `e2e-llm-${Date.now()}`;
	await page.goto("/sign-in");
	await page.getByLabel("Username").fill(E2E_USER);
	await page.getByLabel("Password", { exact: true }).fill(E2E_PASSWORD);
	await page.getByRole("button", { name: "Sign in" }).click();
	await page.getByRole("button", { name: E2E_USER }).waitFor();

	await page.goto("/?settings=connections/new");
	const settings = page.getByRole("dialog", { name: "Settings" });
	await expect(settings.getByText("LLM providers")).toBeVisible();
	await settings.getByRole("button", { name: /^Ollama/ }).click();
	await settings.getByLabel("Name", { exact: true }).fill(name);
	await settings.getByLabel("URL").fill("http://127.0.0.1:11435");
	await settings.getByRole("button", { name: "Check", exact: true }).click();
	await expect(
		settings.getByRole("status").filter({ hasText: "Connected" }),
	).toBeVisible();
	await settings.getByRole("button", { name: "Save" }).click();

	await settings.getByRole("tab", { name: "LLMs" }).click();
	const inUse = settings.getByLabel(`${LLM} in use`);
	await expect(inUse).not.toBeChecked(); // a new LLM starts off
	await inUse.click();
	await expect(inUse).toBeChecked();

	await settings.getByRole("button", { name: `Try ${LLM}` }).click();
	const trying = page.getByRole("dialog", { name: `Try ${LLM}` });
	await trying.getByLabel("Prompt").fill("Say hi in one word.");
	await trying.getByRole("button", { name: "Ask" }).click();
	await expect(trying.getByRole("region", { name: "Answer" })).toContainText(
		"tokens out",
		{ timeout: 60_000 },
	);
	await trying.getByRole("button", { name: "Close" }).first().click();

	await settings.getByRole("tab", { name: "Usage" }).click();
	await expect(settings.getByText("Tokens in").first()).toBeVisible();
	await expect(settings.getByText("Tokens by LLM")).toBeVisible();

	await settings.getByRole("tab", { name: "Advanced" }).click();
	await settings.getByRole("button", { name: "Delete connection" }).click();
	await settings.getByLabel("Type the name to confirm").fill(name);
	await settings.getByRole("button", { name: "Delete", exact: true }).click();
	await expect(page).toHaveURL(/[?&]settings=connections$/);
});
