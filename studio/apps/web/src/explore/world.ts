/**
 * The World a page reads in: the page's `?world=`; without one, the default World
 * when the caller may use it, else their first. The header's World picker sets it.
 */
import { useSearchParams } from "react-router";
import { useWorlds } from "@/model/queries";

export const DEFAULT_WORLD = "default";

/** The World Explore reads in, and the ones the caller may pick; `world` is undefined while loading or when none is theirs. */
export function useExploreWorld(graph: string) {
	const [search] = useSearchParams();
	const worlds = useWorlds(graph);
	const usable = worlds.data
		? [
				...(worlds.data.can_use_default ? [DEFAULT_WORLD] : []),
				...worlds.data.worlds.map((w) => w.name),
			]
		: [];
	const asked = search.get("world");
	const world = asked && usable.includes(asked) ? asked : usable[0];
	return {
		world,
		usable,
		/** Loaded, and no World is the caller's here. */
		none: worlds.isSuccess && usable.length === 0,
	};
}
