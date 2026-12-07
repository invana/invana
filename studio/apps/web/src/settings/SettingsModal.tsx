/**
 * Settings: one modal over whatever page is open, for the work done without
 * leaving it. Its section lives in the URL (`./route.ts`); a section the user
 * may not see falls back to the first one they may. A composing app's own
 * sections (`./SettingsSections.tsx`) are listed after Invana's.
 */

import { Button, NavDialog, type NavDialogGroup } from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { LogOut } from "lucide-react";
import { AuditSection } from "@/audit/AuditSection";
import { CallsSection } from "@/calls/CallsSection";
import { ConnectionsSettings } from "@/connections/ConnectionsSettings";
import { ConversationsSection } from "@/conversations/ConversationsSection";
import { AssistantSection } from "./AssistantSection";
import { extraSections } from "./extraSections";
import { ProfileSection } from "./ProfileSection";
import { useSettingsRoute } from "./route";
import { useSettingsSections } from "./SettingsSections";
import { StorageSection } from "./StorageSection";
import { SETTINGS_SECTIONS } from "./sections";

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
	const section = keys.includes(settings.section) ? settings.section : keys[0];
	const extra = extras.find((s) => s.key === section);

	return (
		<NavDialog
			open={settings.open}
			onOpenChange={(open) => !open && settings.close()}
			title="Settings"
			description="How this Invana is set up."
			groups={groups}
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
			{section === "connections" && (
				<ConnectionsSettings path={settings.path} go={settings.go} />
			)}
			{section === "assistant" && <AssistantSection />}
			{section === "conversations" && <ConversationsSection />}
			{section === "storage" && <StorageSection />}
			{section === "calls" && <CallsSection />}
			{section === "audit" && <AuditSection />}
			{extra?.element}
		</NavDialog>
	);
}
