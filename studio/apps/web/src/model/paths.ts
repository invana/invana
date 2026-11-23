/** Where the Model product's pages are. */

export const modelPaths = {
	graphs: "/model",
	global: (graph: string) => `/g/${graph}/model`,
	model: (graph: string, model: string, tab?: string) =>
		`/g/${graph}/model/models/${model}${tab ? `?tab=${tab}` : ""}`,
	type: (graph: string, model: string, key: string) =>
		`/g/${graph}/model/models/${model}/types/${key}`,
};
