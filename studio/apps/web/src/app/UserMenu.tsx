/** The signed-in user's menu: who they are, the access record for admins, light or dark, and sign out. */

import { type ThemeMode, useTheme } from "@invana/themes";
import {
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuLabel,
	DropdownMenuRadioGroup,
	DropdownMenuRadioItem,
	DropdownMenuSeparator,
	DropdownMenuSub,
	DropdownMenuSubContent,
	DropdownMenuSubTrigger,
	DropdownMenuTrigger,
} from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { useNavigate } from "react-router";

const MODES: { mode: ThemeMode; label: string }[] = [
	{ mode: "light", label: "Light" },
	{ mode: "dark", label: "Dark" },
	{ mode: "system", label: "System" },
];

export function UserMenu() {
	const { user, signOut } = useAuth();
	const { mode, setMode } = useTheme();
	const navigate = useNavigate();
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
				{user.role === "admin" && (
					<DropdownMenuItem onSelect={() => navigate("/access")}>
						Access record
					</DropdownMenuItem>
				)}
				<DropdownMenuSub>
					<DropdownMenuSubTrigger>Appearance</DropdownMenuSubTrigger>
					<DropdownMenuSubContent>
						<DropdownMenuRadioGroup
							value={mode}
							onValueChange={(value) => setMode(value as ThemeMode)}
						>
							{MODES.map(({ mode: value, label }) => (
								<DropdownMenuRadioItem key={value} value={value}>
									{label}
								</DropdownMenuRadioItem>
							))}
						</DropdownMenuRadioGroup>
					</DropdownMenuSubContent>
				</DropdownMenuSub>
				<DropdownMenuSeparator />
				<DropdownMenuItem onSelect={() => void signOut()}>
					Sign out
				</DropdownMenuItem>
			</DropdownMenuContent>
		</DropdownMenu>
	);
}
