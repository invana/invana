/**
 * Deleting a model on the shared airways Graph: a World that sees it blocks the delete
 * and links to where it is let go; once the World is gone the delete asks for the name
 * and removes the model. Everything is driven through the UI; the model is throwaway.
 */
import { expect, test } from "@playwright/test";
import { E2E_GRAPH, E2E_USER } from "./account";
import { signIn } from "./users";

const RUN = Date.now();
const MODEL = `zzdel${RUN}`;
const WORLD = "e2e-delete";
const AIR = "AirRoutes";
const worldUrl = `/g/${E2E_GRAPH}/model/worlds/${WORLD}`;
test.use({ actionTimeout: 10_000 });

const OWL = `@prefix : <https://example.org/zzdel#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
<https://example.org/zzdel> a owl:Ontology .
:Widget a owl:Class ; owl:hasKey ( :serial ) .
:serial a owl:DatatypeProperty ; rdfs:domain :Widget ; rdfs:range xsd:string .
`;

test("a model blocked by a World is let go and then deleted, and the World stays", async ({
	page,
}) => {
	test.setTimeout(120_000);
	await signIn(page, E2E_USER);

	// The kept World, made once and used as it is after.
	await page.goto(worldUrl);
	const editor = page.getByRole("button", { name: "Edit World" });
	if (
		!(await editor.waitFor({ timeout: 10_000 }).then(
			() => true,
			() => false,
		))
	) {
		await page.goto(`/g/${E2E_GRAPH}/model/worlds/default`);
		await page.getByRole("button", { name: "New World" }).click();
		const made = page.getByRole("dialog");
		await made.getByLabel("Name").fill(WORLD);
		await made.getByLabel(AIR, { exact: true }).check();
		await made.getByRole("button", { name: "Create World" }).click();
		await expect(page).toHaveURL(new RegExp(`/model/worlds/${WORLD}$`));
	}

	// A throwaway model with a published version.
	await page.goto(`/g/${E2E_GRAPH}/model`);
	await page.getByRole("button", { name: "New model" }).first().click();
	const create = page.getByRole("dialog");
	await create.getByRole("radio", { name: "A file" }).click();
	await create.getByLabel("File").setInputFiles({
		name: "zzdel.ttl",
		mimeType: "text/turtle",
		buffer: Buffer.from(OWL),
	});
	await create.getByLabel("Widget").check();
	await create.getByLabel("Name").fill(MODEL);
	await create.getByRole("button", { name: "Preview the draft" }).click();
	await create.getByRole("button", { name: "Create draft" }).click();
	await expect(page).toHaveURL(new RegExp(`/models/${MODEL}`));
	await page.getByRole("button", { name: /^Review and publish/ }).click();
	const publish = page.getByRole("dialog");
	await publish.getByLabel(/Why this version/).fill("e2e: first version");
	await publish.getByRole("button", { name: /^Publish v1/ }).click();
	await expect(publish).toHaveCount(0);
	const modelUrl = page.url();

	// Add the model to the kept World.
	await page.goto(worldUrl);
	await page.getByRole("button", { name: "Edit World" }).click();
	const add = page.getByRole("dialog");
	await add.getByLabel(MODEL, { exact: true }).check();
	await add.getByRole("button", { name: "Save World" }).click();
	await expect(page.getByRole("dialog")).toHaveCount(0);
	await expect(
		page.getByRole("region", { name: "What it shows and hides" }),
	).toContainText(MODEL);

	// The World blocks the delete.
	await page.goto(modelUrl);
	await page.getByRole("button", { name: `Actions for ${MODEL}` }).click();
	await page.getByRole("menuitem", { name: "Delete model" }).click();
	const blocked = page.getByRole("alertdialog");
	await expect(blocked.getByText(`Delete model ${MODEL}?`)).toBeVisible();
	await expect(blocked.getByText("Blocked by 1")).toBeVisible();
	await expect(blocked.getByRole("cell", { name: WORLD })).toBeVisible();
	await expect(
		blocked.getByRole("button", { name: "Delete", exact: true }),
	).toBeDisabled();

	// Let it go: the link lands on the World, which then stops seeing the model.
	await blocked
		.getByRole("button", { name: `Remove ${MODEL} from it` })
		.click();
	await expect(page).toHaveURL(new RegExp(`/model/worlds/${WORLD}$`));
	await page.getByRole("button", { name: "Edit World" }).click();
	const drop = page.getByRole("dialog");
	await drop.getByLabel(MODEL, { exact: true }).uncheck();
	await drop.getByRole("button", { name: "Save World" }).click();
	await expect(page.getByRole("dialog")).toHaveCount(0);

	// Nothing blocks it now; the name confirms it.
	await page.goto(modelUrl);
	await page.getByRole("button", { name: `Actions for ${MODEL}` }).click();
	await page.getByRole("menuitem", { name: "Delete model" }).click();
	const confirm = page.getByRole("alertdialog");
	await expect(confirm.getByText("Goes with it")).toBeVisible();
	await expect(confirm.getByText(/Blocked by/)).toHaveCount(0);
	const remove = confirm.getByRole("button", { name: "Delete", exact: true });
	await expect(remove).toBeDisabled();
	await confirm.getByLabel("Type the name to confirm").fill(MODEL);
	await remove.click();
	await expect(page).toHaveURL(new RegExp(`/g/${E2E_GRAPH}/model$`));
	await expect(page.getByRole("link", { name: MODEL })).toHaveCount(0);

	// The kept World is untouched: it still sees AirRoutes.
	await page.goto(worldUrl);
	await page.getByRole("button", { name: "Edit World" }).click();
	const kept = page.getByRole("dialog");
	await expect(kept.getByLabel(AIR, { exact: true })).toBeChecked();
	await kept.getByRole("button", { name: "Cancel" }).click();
});

test("a World is blocked by a board that reads it, then deleted", async ({
	page,
}) => {
	test.setTimeout(120_000);
	const name = `e2e-del-w${Date.now()}`;
	const worldPage = `/g/${E2E_GRAPH}/model/worlds/${name}`;
	await signIn(page, E2E_USER);

	// A throwaway World that sees AirRoutes.
	await page.goto(`/g/${E2E_GRAPH}/model/worlds/default`);
	await page.getByRole("button", { name: "New World" }).click();
	const made = page.getByRole("dialog");
	await made.getByLabel("Name").fill(name);
	await made.getByLabel(AIR, { exact: true }).check();
	await made.getByRole("button", { name: "Create World" }).click();
	await expect(page).toHaveURL(new RegExp(`/model/worlds/${name}$`));

	// A board in that World: pick it in Explore and draw a type.
	await page.goto(`/g/${E2E_GRAPH}/explore`);
	await page.getByRole("button", { name: "World" }).click();
	await page.getByRole("menuitemradio", { name }).click();
	await page.getByRole("button", { name: "Model explorer" }).click();
	await page.getByRole("button", { name: /^airport / }).click();
	await expect(page).toHaveURL(/\/explore\/boards\//);

	// The board blocks the World's delete.
	await page.goto(worldPage);
	await page.getByRole("button", { name: `Actions for ${name}` }).click();
	await page.getByRole("menuitem", { name: "Delete World" }).click();
	const blocked = page.getByRole("alertdialog");
	await expect(blocked.getByText(`Delete World ${name}?`)).toBeVisible();
	await expect(blocked.getByText("Blocked by 1")).toBeVisible();
	await expect(blocked.getByRole("cell", { name: "airport" })).toBeVisible();
	await expect(
		blocked.getByRole("button", { name: "Delete", exact: true }),
	).toBeDisabled();

	// Let it go: open the board and delete it.
	await blocked.getByRole("button", { name: "Open the board" }).click();
	await expect(page).toHaveURL(/\/explore\/boards\//);
	// Delete sits in the board's ⋯ menu, beside Fork.
	await page.getByRole("button", { name: "Board menu" }).click();
	await page.getByText("Delete board", { exact: true }).click();
	const confirmBoard = page.getByRole("alertdialog");
	await confirmBoard.getByRole("button", { name: "Delete board" }).click();
	await expect(confirmBoard).toBeHidden();

	// Nothing blocks the World now.
	await page.goto(worldPage);
	await page.getByRole("button", { name: `Actions for ${name}` }).click();
	await page.getByRole("menuitem", { name: "Delete World" }).click();
	const confirm = page.getByRole("alertdialog");
	await expect(confirm.getByText(/Blocked by/)).toHaveCount(0);
	const remove = confirm.getByRole("button", { name: "Delete", exact: true });
	await expect(remove).toBeEnabled();
	await remove.click();
	await expect(page).toHaveURL(
		new RegExp(`/g/${E2E_GRAPH}/model/worlds/default$`),
	);
});
