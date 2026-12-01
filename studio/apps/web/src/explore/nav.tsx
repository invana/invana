/**
 * Explore's views column, as props for the kit's `NavVertical` (the shell's `leftNav`).
 *
 * | Part | Shows |
 * |---|---|
 * | views | Boards explorer (the caller's boards) and Model explorer (the World's node and edge types), each the left section's view |
 * | foot | the account, added by the shell; its menu holds Settings |
 *
 * The view picked is kept per browser (`view.ts`). It gives Explore the same rail and fold (⌘B) as Model.
 */
import type { NavVerticalProps } from "@invana/ui";
import { LayoutDashboard, Shapes } from "lucide-react";
import { setExploreView, useExploreView } from "./view";

export function useExploreNavVertical(): NavVerticalProps {
	const view = useExploreView();
	return {
		activeKey: view,
		groups: [
			{
				items: [
					{
						key: "boards",
						name: "Boards explorer",
						icon: LayoutDashboard,
						onClick: () => setExploreView("boards"),
					},
					{
						key: "models",
						name: "Model explorer",
						icon: Shapes,
						onClick: () => setExploreView("models"),
					},
				],
			},
		],
	};
}
