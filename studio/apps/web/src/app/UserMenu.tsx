/**
 * The signed-in person's account row: who they are; it opens Settings, where Sign out is. A platform admin has
 * an Admin entry above it, opening `/admin`.
 *
 * | Part | Where |
 * |---|---|
 * | `useAccountNavItem` | the views column's foot: Admin (platform admins only), then the name, opening Settings; every page has the column, so this is the one place |
 */

import type { NavItemConfig } from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { ShieldCheck } from "lucide-react";
import { useMemo } from "react";
import { useNavigate } from "react-router";
import { useSettingsRoute } from "@/settings/route";

const initial = (name: string) => name.trim().charAt(0).toUpperCase() || "?";

/** The views column's account row: the person's initial and name, opening Settings on Profile. */
export function useAccountNavItem(): NavItemConfig[] {
	const { user } = useAuth();
	const settings = useSettingsRoute();
	const navigate = useNavigate();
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
		...(user.is_platform_admin
			? [
					{
						key: "admin",
						name: "Admin",
						icon: ShieldCheck,
						onClick: () => navigate("/admin"),
					},
				]
			: []),
		{
			key: "account",
			name,
			icon: Initial,
			onClick: () => settings.go("profile"),
		},
	];
}
