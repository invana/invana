/** Where Explore's pages are; `world` is the World picked in the left section. */

const query = (world?: string) =>
	world ? `?world=${encodeURIComponent(world)}` : "";

export const explorePaths = {
	home: (graph: string, world?: string) => `/g/${graph}/explore${query(world)}`,
	board: (graph: string, board: string, world?: string) =>
		`/g/${graph}/explore/boards/${board}${query(world)}`,
};
