/**
 * Settings › Appearance: the theme, light / dark / system, and the accent: what the status bar's theme menu used
 * to hold. The choice is the browser's own, kept by the theme provider.
 */
import { ThemeSelector } from "@invana/themes";
import { SectionHeader } from "@invana/ui";
import { Monitor, Moon, Sun } from "lucide-react";

const MODE_ICONS = { light: Sun, dark: Moon, system: Monitor };

export function AppearanceSection() {
	return (
		<div className="flex flex-col gap-4">
			<SectionHeader title="Appearance" />
			<p className="text-muted-foreground">
				How Invana looks on this browser: the theme, light or dark, and the
				accent.
			</p>
			<ThemeSelector layout="form" modeIcons={MODE_ICONS} />
		</div>
	);
}
