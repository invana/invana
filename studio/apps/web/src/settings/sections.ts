/**
 * Invana's own Settings sections, in the order its left nav lists them: the
 * list the Settings modal draws and search finds by name, ahead of any a
 * composing app provides (`./SettingsSections.tsx`).
 */
import type { NavDialogItem } from "@invana/ui";
import {
	Database,
	HardDrive,
	MessageSquare,
	ShieldCheck,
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
	{ key: "audit", label: "Audit", icon: ShieldCheck },
	{ key: "storage", label: "Storage", icon: HardDrive },
];
