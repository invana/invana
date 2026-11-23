/**
 * Settings: one modal over whatever page is open, for the work done without
 * leaving it. Its section lives in the URL (`./route.ts`); a section the user
 * may not see falls back to the first one they may.
 */

import { NavDialog, type NavDialogGroup } from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { Database, Palette, ShieldCheck } from "lucide-react";
import { AccessRecordSection } from "@/access/AccessRecordSection";
import { ConnectionDetail } from "@/connections/ConnectionDetail";
import { ConnectionsSection } from "@/connections/ConnectionsSection";
import { AppearanceSection } from "./AppearanceSection";
import { useSettingsRoute } from "./route";

export function SettingsModal() {
	const { user } = useAuth();
	const settings = useSettingsRoute();
	if (!user) return null;

	const groups: NavDialogGroup[] = [
		{
			items: [
				{ key: "appearance", label: "Appearance", icon: Palette },
				{ key: "connections", label: "Connections", icon: Database },
			],
		},
	];
	if (user.role === "admin") {
		groups.push({
			label: "Admin",
			items: [{ key: "access", label: "Access record", icon: ShieldCheck }],
		});
	}
	const keys = groups.flatMap((g) => g.items.map((i) => i.key));
	const section = keys.includes(settings.section) ? settings.section : keys[0];

	return (
		<NavDialog
			open={settings.open}
			onOpenChange={(open) => !open && settings.close()}
			title="Settings"
			description="How this Invana is set up."
			groups={groups}
			activeKey={section}
			onSelect={settings.go}
		>
			{section === "appearance" && <AppearanceSection />}
			{section === "connections" &&
				(settings.detail ? (
					<ConnectionDetail
						id={settings.detail}
						onBack={() => settings.go("connections")}
					/>
				) : (
					<ConnectionsSection
						onOpen={(connection) => settings.go(`connections/${connection.id}`)}
					/>
				))}
			{section === "access" && <AccessRecordSection />}
		</NavDialog>
	);
}
