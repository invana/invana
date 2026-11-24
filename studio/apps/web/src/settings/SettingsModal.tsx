/**
 * Settings: one modal over whatever page is open, for the work done without
 * leaving it. Its section lives in the URL (`./route.ts`); a section the user
 * may not see falls back to the first one they may.
 */

import { NavDialog, type NavDialogGroup } from "@invana/ui";
import { useAuth, useRole } from "@invana-studio/auth";
import { Database, HardDrive, Palette, ShieldCheck } from "lucide-react";
import { AccessRecordSection } from "@/access/AccessRecordSection";
import { ConnectionsSettings } from "@/connections/ConnectionsSettings";
import { AppearanceSection } from "./AppearanceSection";
import { useSettingsRoute } from "./route";
import { StorageSection } from "./StorageSection";

export function SettingsModal() {
	const { user } = useAuth();
	const { isAdmin } = useRole();
	const settings = useSettingsRoute();
	if (!user) return null;

	const groups: NavDialogGroup[] = [
		{
			items: [
				{ key: "appearance", label: "Appearance", icon: Palette },
				{ key: "connections", label: "Connections", icon: Database },
				{ key: "storage", label: "Storage", icon: HardDrive },
			],
		},
	];
	if (isAdmin) {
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
			{section === "connections" && (
				<ConnectionsSettings path={settings.path} go={settings.go} />
			)}
			{section === "storage" && <StorageSection />}
			{section === "access" && <AccessRecordSection />}
		</NavDialog>
	);
}
