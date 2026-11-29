/**
 * Settings' sections, in the order its left nav lists them: the one list the
 * Settings modal draws and search finds by name.
 */
import type { NavDialogItem } from "@invana/ui";
import {
	Activity,
	Database,
	HardDrive,
	MessageSquare,
	Sparkles,
	User,
	Wrench,
} from "lucide-react";

export const SETTINGS_SECTIONS: NavDialogItem[] = [
	{ key: "profile", label: "Profile", icon: User },
	{ key: "connections", label: "Connections", icon: Database },
	{ key: "assistant", label: "Assistant", icon: Sparkles },
	{ key: "conversations", label: "Conversations", icon: MessageSquare },
	{ key: "calls", label: "Tool calls", icon: Wrench },
	{ key: "activity", label: "Activity", icon: Activity },
	{ key: "storage", label: "Storage", icon: HardDrive },
];
