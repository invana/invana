/**
 * The signed-in person's menu: who they are, Settings, the access record for admins, and sign out.
 *
 * | Part | Where |
 * |---|---|
 * | `UserMenu` | the header's right end, a round initial, only where there is no views column (Home) |
 * | `useAccountNavItem` | the views column's foot, the name with the same menu |
 */

import {
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuLabel,
	DropdownMenuSeparator,
	DropdownMenuTrigger,
	type NavItemConfig,
	type NavMenuItem,
} from "@invana/ui";
import { useAuth, useRole } from "@invana-studio/auth";
import { LogOut, Settings, ShieldCheck } from "lucide-react";
import { useMemo } from "react";
import { useSettingsRoute } from "@/settings/route";

/** The menu's entries, shared by the header and the views column. */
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

export function UserMenu() {
	const { user } = useAuth();
	const items = useAccountMenu();
	if (!user) return null;

	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button
					variant="outline"
					size="icon-sm"
					className="rounded-full bg-muted font-semibold"
					aria-label={`${user.display_name}, your account`}
				>
					{initial(user.display_name)}
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="end">
				<DropdownMenuLabel>{user.email}</DropdownMenuLabel>
				{items.map((item) => (
					<div key={item.id}>
						{item.separatorBefore && <DropdownMenuSeparator />}
						<DropdownMenuItem onSelect={item.onSelect}>
							{item.label}
						</DropdownMenuItem>
					</div>
				))}
			</DropdownMenuContent>
		</DropdownMenu>
	);
}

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
