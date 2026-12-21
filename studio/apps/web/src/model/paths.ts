/** Where the Model product's pages are. */

export const modelPaths = {
	global: (graph: string) => `/g/${graph}/model`,
	database: (graph: string) => `/g/${graph}/model/database`,
	conformance: (graph: string, type?: string) =>
		`/g/${graph}/model/conformance${type ? `?type=${encodeURIComponent(type)}` : ""}`,
	health: (graph: string, model?: string) =>
		`/g/${graph}/model/health${model ? `?model=${encodeURIComponent(model)}` : ""}`,
	usage: (graph: string, model?: string) =>
		`/g/${graph}/model/usage${model ? `?model=${encodeURIComponent(model)}` : ""}`,
	performance: (graph: string, model?: string) =>
		`/g/${graph}/model/performance${model ? `?model=${encodeURIComponent(model)}` : ""}`,
	/** The global model with a stitch selected, its card open. */
	stitch: (graph: string, id: string) => `/g/${graph}/model?stitch=${id}`,
	history: (graph: string) => `/g/${graph}/model/history`,
	world: (graph: string, world: string) => `/g/${graph}/model/worlds/${world}`,
	model: (graph: string, model: string, tab?: string) =>
		`/g/${graph}/model/models/${model}${tab ? `?tab=${tab}` : ""}`,
	/** What drafting the model from the data read and chose. */
	drafted: (graph: string, model: string) =>
		`/g/${graph}/model/models/${model}/drafted`,
	type: (graph: string, model: string, key: string) =>
		`/g/${graph}/model/models/${model}/types/${key}`,
	records: (graph: string, model?: string, type?: string) =>
		model && type
			? `/g/${graph}/model/records/${model}/${type}`
			: `/g/${graph}/model/records`,
	record: (graph: string, model: string, type: string, key: string) =>
		`/g/${graph}/model/records/${model}/${type}/${encodeURIComponent(key)}`,
	loads: (graph: string) => `/g/${graph}/model/loads`,
	load: (graph: string, id: string) => `/g/${graph}/model/loads/${id}`,
};
