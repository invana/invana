/**
 * Explore's views column, as props for the kit's `NavVertical` (the shell's `leftNav`).
 *
 * | Part | Shows |
 * |---|---|
 * | views | Boards, the one view Explore has: its tree column holds the caller's boards and the World's types |
 * | foot | Settings; the account is added by the shell |
 *
 * It gives Explore the same rail, fold (⌘B) and Settings as Model, so no page of
 * Studio lacks them.
 */
import type { NavVerticalProps } from "@invana/ui";
import { LayoutDashboard, Settings } from "lucide-react";
import { useSettingsRoute } from "@/settings/route";

export function useExploreNavVertical(): NavVerticalProps {
	const settings = useSettingsRoute();
	return {
		activeKey: "boards",
		groups: [
			{
				items: [{ key: "boards", name: "Boards", icon: LayoutDashboard }],
			},
		],
		bottomNavItems: [
			{
				key: "settings",
				name: "Settings",
				icon: Settings,
				onClick: () => settings.go("appearance"),
			},
		],
	};
}
