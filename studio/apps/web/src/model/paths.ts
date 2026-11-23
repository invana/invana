/** Where the Model product's pages are. */

export const modelPaths = {
	graphs: "/model",
	global: (graph: string) => `/g/${graph}/model`,
	database: (graph: string) => `/g/${graph}/model/database`,
	stitches: (graph: string) => `/g/${graph}/model/stitches`,
	guardrails: (graph: string) => `/g/${graph}/model/guardrails`,
	world: (graph: string, world: string) => `/g/${graph}/model/worlds/${world}`,
	model: (graph: string, model: string, tab?: string) =>
		`/g/${graph}/model/models/${model}${tab ? `?tab=${tab}` : ""}`,
	type: (graph: string, model: string, key: string) =>
		`/g/${graph}/model/models/${model}/types/${key}`,
};
