/** The signed-in user's menu: who they are, Settings, the access record for admins, and sign out. */

import {
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuLabel,
	DropdownMenuSeparator,
	DropdownMenuTrigger,
} from "@invana/ui";
import { useAuth, useRole } from "@invana-studio/auth";
import { useSettingsRoute } from "@/settings/route";

export function UserMenu() {
	const { user, signOut } = useAuth();
	const { isAdmin } = useRole();
	const settings = useSettingsRoute();
	if (!user) return null;

	return (
		<DropdownMenu>
			<DropdownMenuTrigger asChild>
				<Button variant="ghost" size="sm">
					{user.display_name}
				</Button>
			</DropdownMenuTrigger>
			<DropdownMenuContent align="end">
				<DropdownMenuLabel>{user.email}</DropdownMenuLabel>
				<DropdownMenuSeparator />
				<DropdownMenuItem onSelect={() => settings.go("appearance")}>
					Settings
				</DropdownMenuItem>
				{isAdmin && (
					<DropdownMenuItem onSelect={() => settings.go("access")}>
						Access record
					</DropdownMenuItem>
				)}
				<DropdownMenuSeparator />
				<DropdownMenuItem onSelect={() => void signOut()}>
					Sign out
				</DropdownMenuItem>
			</DropdownMenuContent>
		</DropdownMenu>
	);
}
