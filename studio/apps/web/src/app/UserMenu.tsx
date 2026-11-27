/**
 * The signed-in person's menu: who they are, Settings, the access record for admins, and sign out.
 *
 * | Part | Where |
 * |---|---|
 * | `useAccountNavItem` | the views column's foot, the name with the menu; every page has the column, so this is the one place |
 */

import type { NavItemConfig, NavMenuItem } from "@invana/ui";
import { useAuth, useRole } from "@invana-studio/auth";
import { LogOut, Settings, ShieldCheck } from "lucide-react";
import { useMemo } from "react";
import { useSettingsRoute } from "@/settings/route";

/** The menu's entries, for the views column. */
function useAccountMenu(): NavMenuItem[] {
	const { signOut } = useAuth();
	const { isAdmin } = useRole();
	const settings = useSettingsRoute();
	return [
		{
			id: "settings",
			label: "Settings",
			icon: Settings,
			onSelect: () => settings.go("appearance"),
		},
		...(isAdmin
			? [
					{
						id: "access",
						label: "Access record",
						icon: ShieldCheck,
						onSelect: () => settings.go("access"),
					},
				]
			: []),
		{
			id: "sign-out",
			label: "Sign out",
			icon: LogOut,
			separatorBefore: true,
			onSelect: () => void signOut(),
		},
	];
}

const initial = (name: string) => name.trim().charAt(0).toUpperCase() || "?";

/** The views column's account row: the person's initial and name, opening the same menu. */
export function useAccountNavItem(): NavItemConfig[] {
	const { user } = useAuth();
	const menuItems = useAccountMenu();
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
	return [{ key: "account", name, icon: Initial, menuItems }];
}
