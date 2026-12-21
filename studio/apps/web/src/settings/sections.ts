/**
 * Invana's own Settings sections, in the order its left nav lists them: the
 * list the Settings modal draws and search finds by name, ahead of any a
 * composing app provides (`./SettingsSections.tsx`).
 */
import type { NavDialogItem } from "@invana/ui";
import {
	Activity,
	Database,
	HardDrive,
	Palette,
	Sparkles,
	User,
} from "lucide-react";

export const SETTINGS_SECTIONS: NavDialogItem[] = [
	{ key: "profile", label: "Profile", icon: User },
	{ key: "appearance", label: "Appearance", icon: Palette },
	{ key: "connections", label: "Connections", icon: Database },
	{ key: "agents", label: "Agents", icon: Sparkles },
	{ key: "assistant", label: "Assistant", icon: Sparkles },
	{ key: "activity", label: "Activity", icon: Activity },
	{ key: "storage", label: "Storage", icon: HardDrive },
];

/**
 * Sections that moved into Activity, by their old `?settings=` key. Each old key still opens its own list (so a
 * call's or a conversation's drill-in keeps working) under Activity's nav row.
 */
export const ACTIVITY_VIEWS = ["audit", "conversations", "calls"] as const;
export type ActivityView = (typeof ACTIVITY_VIEWS)[number];

/** The nav row a `?settings=` key lights: its own, or Activity for a key that moved into it. */
export function navKey(section: string): string {
	return (ACTIVITY_VIEWS as readonly string[]).includes(section)
		? "activity"
		: section;
}
