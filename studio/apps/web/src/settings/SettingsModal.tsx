/**
 * Settings: one modal over whatever page is open, for the work done without
 * leaving it. Its section lives in the URL (`./route.ts`); a section the user
 * may not see falls back to the first one they may; the old Conversations, Tool calls and Audit keys open Activity. A composing app's own
 * sections (`./SettingsSections.tsx`) are listed after Invana's.
 */

import { Button, NavDialog, type NavDialogGroup } from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { LogOut } from "lucide-react";
import { ConnectionsSettings } from "@/connections/ConnectionsSettings";
import { ActivitySection } from "./ActivitySection";
import { AgentsSection } from "./AgentsSection";
import { AppearanceSection } from "./AppearanceSection";
import { AssistantSection } from "./AssistantSection";
import { extraSections } from "./extraSections";
import { ProfileSection } from "./ProfileSection";
import { useSettingsRoute } from "./route";
import { useSettingsSections } from "./SettingsSections";
import { StorageSection } from "./StorageSection";
import { navKey, SETTINGS_SECTIONS } from "./sections";

export function SettingsModal() {
	const { user, signOut } = useAuth();
	const settings = useSettingsRoute();
	const provided = useSettingsSections();
	if (!user) return null;

	const extras = extraSections(
		SETTINGS_SECTIONS.map((s) => s.key),
		provided,
		user,
	);
	const groups: NavDialogGroup[] = [
		{
			items: [
				...SETTINGS_SECTIONS,
				...extras.map(({ key, label, icon }) => ({ key, label, icon })),
			],
		},
	];
	const keys = groups.flatMap((g) => g.items.map((i) => i.key));
	const key = navKey(settings.section);
	const section = keys.includes(key) ? key : keys[0];
	const extra = extras.find((s) => s.key === section);

	return (
		<NavDialog
			open={settings.open}
			onOpenChange={(open) => !open && settings.close()}
			title="Settings"
			description="How this Invana is set up."
			groups={groups}
			searchPlaceholder="Search settings"
			activeKey={section}
			onSelect={settings.go}
			leftNavFooter={
				<Button
					variant="ghost"
					size="sm"
					className="w-full justify-start"
					onClick={() => void signOut()}
				>
					<LogOut />
					Sign out
				</Button>
			}
		>
			{section === "profile" && <ProfileSection />}
			{section === "appearance" && <AppearanceSection />}
			{section === "connections" && (
				<ConnectionsSettings path={settings.path} go={settings.go} />
			)}
			{section === "agents" && <AgentsSection />}
			{section === "assistant" && <AssistantSection />}
			{section === "storage" && <StorageSection />}
			{section === "activity" && (
				<ActivitySection
					section={settings.section}
					path={settings.path}
					go={settings.go}
				/>
			)}
			{extra?.element}
		</NavDialog>
	);
}
