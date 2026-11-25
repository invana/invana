/** Where Explore's pages are; `world` is the World picked in the left section. */

const query = (world?: string, story?: boolean) => {
	const q = [
		...(world ? [`world=${encodeURIComponent(world)}`] : []),
		...(story ? ["story=1"] : []),
	];
	return q.length ? `?${q.join("&")}` : "";
};

export const explorePaths = {
	home: (graph: string, world?: string) => `/g/${graph}/explore${query(world)}`,
	/** `story` opens the board with its Story playing. */
	board: (graph: string, board: string, world?: string, story?: boolean) =>
		`/g/${graph}/explore/boards/${board}${query(world, story)}`,
};
