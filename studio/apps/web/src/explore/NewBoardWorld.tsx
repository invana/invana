/**
 * The World a new board starts in, picked where Explore has no board open: the page's `?world=`, which a drawn type
 * and the assistant's next board read too. An open board switches its own World from its header (`toKit.ts`).
 */
import { RichSelect } from "@invana/ui";
import { Compass } from "lucide-react";
import { useLocation, useNavigate } from "react-router";
import { worldLabel } from "./toKit";
import { useExploreWorld } from "./world";

export function NewBoardWorld({ graph }: { graph: string }) {
	const { pathname } = useLocation();
	const navigate = useNavigate();
	const { world, usable } = useExploreWorld(graph);
	if (!world) return null;
	return (
		<RichSelect
			appearance="inline"
			chevron="up-down"
			label="World"
			triggerAriaLabel="World for a new board"
			triggerIcon={Compass}
			value={world}
			triggerClassName="h-control-sm font-semibold"
			disabled={usable.length < 2}
			options={usable.map((w) => ({ value: w, label: worldLabel(w) }))}
			onChange={(next) =>
				navigate(`${pathname}?world=${encodeURIComponent(next as string)}`)
			}
		/>
	);
}
