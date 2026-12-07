/**
 * The signed-in person's account row: who they are; it opens Settings, where Sign out is. An app that composes
 * Studio adds its own entries through `AccountItemsProvider` (`web/account`), each above the row while its
 * `visible(user)` holds.
 *
 * | Part | Where |
 * |---|---|
 * | `useAccountNavItem` | the views column's foot: a composing app's entries, then the name, opening Settings; every page has the column, so this is the one place |
 */

import type { NavItemConfig } from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { useMemo } from "react";
import { useNavigate } from "react-router";
import { useAccountItems } from "@/account/AccountItems";
import { useSettingsRoute } from "@/settings/route";

const initial = (name: string) => name.trim().charAt(0).toUpperCase() || "?";

/** The views column's account row: the person's initial and name, opening Settings on Profile. */
export function useAccountNavItem(): NavItemConfig[] {
	const { user } = useAuth();
	const settings = useSettingsRoute();
	const navigate = useNavigate();
	const extra = useAccountItems();
	const name = user?.display_name ?? "";
	const Initial = useMemo(
		() =>
			function Initial({ className }: { className?: string }) {
				return (
					<span
						aria-hidden
						className={`${className ?? ""} inline-flex items-center justify-center rounded-full bg-muted text-xs font-semibold`}
					>
						{initial(name)}
					</span>
				);
			},
		[name],
	);
	if (!user) return [];
	return [
		...extra
			.filter((item) => item.visible(user))
			.map(({ key, name, icon, to }) => ({
				key,
				name,
				icon,
				onClick: () => navigate(to),
			})),
		{
			key: "account",
			name,
			icon: Initial,
			onClick: () => settings.go("profile"),
		},
	];
}
