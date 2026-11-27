/**
 * Home's views column, as props for the kit's `NavVertical` (the shell's `leftNav`).
 *
 * | Part | Shows |
 * |---|---|
 * | views | Home, the one view it has |
 * | foot | the account, added by the shell; its menu holds Settings |
 *
 * It gives Home the same rail and fold (⌘B) as Explore and Model.
 */
import type { NavVerticalProps } from "@invana/ui";
import { House } from "lucide-react";

export function useHomeNavVertical(): NavVerticalProps {
	return {
		activeKey: "home",
		groups: [{ items: [{ key: "home", name: "Home", icon: House }] }],
	};
}
