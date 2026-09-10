import { UserMenu } from "@/components/header/UserMenu";
import {
	type SettingsSection,
	useSettingsPanel,
} from "@/pages/graphs-detail/shell/useSettingsPanel";
import {
	Activity,
	Bot,
	Compass,
	type Database,
	FolderOpen,
	Info,
	Layers,
	Link2,
	ListChecks,
	ListTree,
	Settings,
	Sparkles,
	Table2,
	Wand2,
	Workflow,
} from "lucide-react";

interface SectionMeta {
	key: SettingsSection;
	label: string;
	icon: typeof Database;
}

// Membership is binary (docs/for-developers/modules/identity-and-access/features/membership.md) — every member sees every section; there is
// no admin-only gating and no Members/Invitations management section.
const SETTINGS_SECTIONS: SectionMeta[] = [
	// "Info" is a read-only overview of the graph (status + stats). The database
	// connection is a *group inside Settings* rather than an icon of its own
	// (connect-a-database.md CD6) — settings is two groups, both fields.
	{ key: "info", label: "Info", icon: Info },
	{ key: "llms", label: "LLMs", icon: Sparkles },
	{ key: "skills", label: "Skills", icon: Wand2 },
	// Events (docs/for-developers/modules/operate/features/audit-and-activity.md) — the graph's audit log.
	{ key: "events", label: "Events", icon: Activity },
	// Settings sits at the bottom of the rail, just above the profile menu.
	{ key: "settings", label: "Settings", icon: Settings },
];

// The panels the page itself owns — the top group of the rail. Since the one page (docs/for-developers/modules/explore/spec.md)
// O2 there is no Explorer / Modeller mode switch: the Model panel is one of
// these, and a model draft opens as a canvas tab rather than as a different
// page. The work surfaces (docs/for-developers/modules/work/spec.md) add four more.
//
// **Sessions is not here.** It is the assistant drawer, on the right
// (docs/for-developers/modules/explore/features/the-assistant-drawer.md AD1/AD6),
// reached from the header's Assistant control — the one trigger, in the one
// place, on every surface. A rail icon would be a second door onto a panel that
// does not live in this column.
const VIEW_SECTIONS: SectionMeta[] = [
	{ key: "model", label: "Model", icon: ListTree },
	// Links is its own panel rather than a tab inside Model: it is about the
	// space *between* models, and the global model it derives spans all of them
	// (docs/for-developers/modules/connect-and-model/features/stitch-models.md).
	{ key: "links", label: "Links", icon: Link2 },
	// Datasets is a view, not a setting: what it answers — what landed, and what
	// was reported instead of written — is work
	// (docs/for-developers/modules/bring-data-in/features/inspect-what-landed.md).
	{ key: "datasets", label: "Datasets", icon: Layers },
	// Projection templates decide what an answer looks like
	// (docs/for-developers/modules/ask/features/projections.md), so they sit with
	// the other things a person authors rather than under Settings.
	{ key: "templates", label: "Templates", icon: Table2 },
	{ key: "projects", label: "Projects", icon: FolderOpen },
	{ key: "tasks", label: "Tasks", icon: ListChecks },
	{ key: "agents", label: "Agents", icon: Bot },
	{ key: "workflows", label: "Workflows", icon: Workflow },
];

/**
 * The one left rail (icon column). Surfaces:
 *
 * - Top: the page's own panels — Model · Layers · Links · Datasets · Templates ·
 *   Projects · Tasks · Agents · Workflows. Every one is a `?settings` key, so
 *   the whole rail is a single-open accordion with one mechanism. Sessions is
 *   not among them: it is the assistant drawer, on the right, opened from the
 *   header.
 * - Bottom: one icon per settings section (Info / Connection / LLMs / Skills /
 *   Datasets / Events / Settings).
 * - Very bottom (`bottom` slot, below a separator): the user profile menu.
 *
 * **There is no mode switch** (docs/for-developers/modules/explore/spec.md). The Explorer / Modeller toggle was
 * the last top-level one in Studio, and it switched *pages* when everything
 * else switches *content* — so it is gone, and the header breadcrumb answers
 * "where am I?" without being a control.
 */
export function useGraphLeftNav(
	// The Layers panel is a `data`-only affordance (docs/for-developers/modules/explore/features/selection-and-the-panel.md) and needs a
	// live canvas, so it appears only while one is open. The rail took a
	// username, slug and active tab before the one page (docs/for-developers/modules/explore/spec.md) — all three existed only
	// to navigate between the two pages there used to be.
	showLayers = false,
) {
	const settingsPanel = useSettingsPanel();

	// `my-1.5` adds breathing room between rail items — the theme's own
	// section wrapper only gives them `gap-1`, which reads as crowded.
	//
	// The theme's NavVertical tracks its OWN "last clicked" highlight in internal
	// state, and renders the top and bottom groups as two *separate* NavItems —
	// so each keeps its own active item and two icons can look lit at once. We
	// drive the highlight from our single app state instead, forcing it with `!`
	// to override the theme's internal one so exactly one rail icon is ever lit.
	// Inactive items re-assert hover (also with `!`) so the override doesn't kill
	// hover feedback.
	const activeClass = (active: boolean) =>
		active
			? "my-1.5 !bg-primary/15 !text-primary !ring-primary/25"
			: "my-1.5 !bg-transparent !text-foreground !ring-transparent hover:!bg-primary/10 hover:!text-primary hover:!ring-primary/25";

	// One toggle for every icon — open the section, or close it if it's already
	// the open one (identical to the bottom-rail behaviour below).
	const toggleSection = (key: SettingsSection) =>
		settingsPanel.isOpen && settingsPanel.section === key
			? settingsPanel.close()
			: settingsPanel.setSection(key);

	const railItem = (meta: SectionMeta) => {
		const active = settingsPanel.isOpen && settingsPanel.section === meta.key;
		return {
			name: meta.label,
			icon: meta.icon,
			iconClassName: "w-5 h-5",
			tooltipSide: "right" as const,
			className: activeClass(active),
			onClick: () => toggleSection(meta.key),
		};
	};

	// One rail, one page. Layers slots in after Model because it belongs to the
	// canvas rather than to a noun, and it only shows with a live one.
	// Explorer is the first icon and the resting one: with no rail key open the
	// left column is already the Explorer's own panel — the graph's type list,
	// which is the legend for the canvas beside it
	// (selection-and-the-panel.md). So the item does not open a panel, it
	// *closes* whatever is covering the one that is always there, and it is lit
	// exactly when nothing else is.
	const explorerItem = {
		name: "Explorer",
		icon: Compass,
		iconClassName: "w-5 h-5",
		tooltipSide: "right" as const,
		className: activeClass(!settingsPanel.isOpen),
		onClick: () => settingsPanel.close(),
	};

	const topNavItems = [
		explorerItem,
		railItem(VIEW_SECTIONS[0]),
		...(showLayers
			? [railItem({ key: "layers", label: "Layers", icon: Layers })]
			: []),
		...VIEW_SECTIONS.slice(1).map(railItem),
	];

	// Each section icon is a toggle: clicking the open section closes the panel,
	// clicking any other opens/switches to it — the same single `?settings` param
	// shared with the top view icons keeps the whole rail single-open.
	const bottomNavItems = SETTINGS_SECTIONS.map((s, i) => {
		const active = settingsPanel.isOpen && settingsPanel.section === s.key;
		return {
			name: s.label,
			icon: s.icon,
			iconClassName: "w-5 h-5",
			tooltipSide: "right" as const,
			className: activeClass(active),
			// Separate the settings icons from the profile menu pinned below.
			showSeperator: i === SETTINGS_SECTIONS.length - 1,
			onClick: () => toggleSection(s.key),
		};
	});

	// Profile menu sits at the very bottom of the rail, below the separator.
	return { topNavItems, bottomNavItems, bottom: <UserMenu /> };
}
