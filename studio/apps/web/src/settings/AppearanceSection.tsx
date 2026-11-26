/** Settings › Appearance: light, dark, or follow the system. */

import { type ThemeMode, useTheme } from "@invana/themes";
import { SectionHeader, SegmentedControl } from "@invana/ui";

const MODES: { value: ThemeMode; label: string }[] = [
	{ value: "light", label: "Light" },
	{ value: "dark", label: "Dark" },
	{ value: "system", label: "System" },
];

export function AppearanceSection() {
	const { mode, setMode } = useTheme();
	return (
		<div className="space-y-4">
			<SectionHeader title="Appearance" />
			<SegmentedControl
				aria-label="Theme"
				options={MODES}
				value={mode}
				onValueChange={(value) => setMode(value as ThemeMode)}
			/>
		</div>
	);
}
