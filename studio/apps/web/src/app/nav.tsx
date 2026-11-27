/**
 * Home's views column, as props for the kit's `NavVertical` (the shell's `leftNav`).
 *
 * | Part | Shows |
 * |---|---|
 * | views | Home, the one view it has |
 * | foot | Settings; the account is added by the shell |
 *
 * It gives Home the same rail, fold (⌘B) and Settings as Explore and Model.
 */
import type { NavVerticalProps } from "@invana/ui";
import { House, Settings } from "lucide-react";
import { useSettingsRoute } from "@/settings/route";

export function useHomeNavVertical(): NavVerticalProps {
	const settings = useSettingsRoute();
	return {
		activeKey: "home",
		groups: [{ items: [{ key: "home", name: "Home", icon: House }] }],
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
