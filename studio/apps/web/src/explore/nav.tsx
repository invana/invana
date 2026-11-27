/**
 * Explore's views column, as props for the kit's `NavVertical` (the shell's `leftNav`).
 *
 * | Part | Shows |
 * |---|---|
 * | views | Boards, the one view Explore has: its tree column holds the caller's boards and the World's types |
 * | foot | the account, added by the shell; its menu holds Settings |
 *
 * It gives Explore the same rail and fold (⌘B) as Model, so no page of
 * Studio lacks them.
 */
import type { NavVerticalProps } from "@invana/ui";
import { LayoutDashboard } from "lucide-react";

export function useExploreNavVertical(): NavVerticalProps {
	return {
		activeKey: "boards",
		groups: [
			{
				items: [{ key: "boards", name: "Boards", icon: LayoutDashboard }],
			},
		],
	};
}
