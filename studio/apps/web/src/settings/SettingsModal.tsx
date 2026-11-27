/**
 * Settings: one modal over whatever page is open, for the work done without
 * leaving it. Its section lives in the URL (`./route.ts`); a section the user
 * may not see falls back to the first one they may.
 */

import { Button, NavDialog, type NavDialogGroup } from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import {
	Activity,
	Database,
	HardDrive,
	LogOut,
	MessageSquare,
	Palette,
	Sparkles,
	User,
	Wrench,
} from "lucide-react";
import { ActivitySection } from "@/activity/ActivitySection";
import { CallsSection } from "@/calls/CallsSection";
import { ConnectionsSettings } from "@/connections/ConnectionsSettings";
import { ConversationsSection } from "@/conversations/ConversationsSection";
import { AppearanceSection } from "./AppearanceSection";
import { AssistantSection } from "./AssistantSection";
import { ProfileSection } from "./ProfileSection";
import { useSettingsRoute } from "./route";
import { StorageSection } from "./StorageSection";

export function SettingsModal() {
	const { user, signOut } = useAuth();
	const settings = useSettingsRoute();
	if (!user) return null;

	const groups: NavDialogGroup[] = [
		{
			items: [
				{ key: "profile", label: "Profile", icon: User },
				{ key: "appearance", label: "Appearance", icon: Palette },
				{ key: "connections", label: "Connections", icon: Database },
				{ key: "assistant", label: "Assistant", icon: Sparkles },
				{ key: "conversations", label: "Conversations", icon: MessageSquare },
				{ key: "calls", label: "Tool calls", icon: Wrench },
				{ key: "activity", label: "Activity", icon: Activity },
				{ key: "storage", label: "Storage", icon: HardDrive },
			],
		},
	];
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
			{section === "assistant" && <AssistantSection />}
			{section === "conversations" && <ConversationsSection />}
			{section === "storage" && <StorageSection />}
			{section === "calls" && <CallsSection />}
			{section === "activity" && <ActivitySection />}
		</NavDialog>
	);
}
