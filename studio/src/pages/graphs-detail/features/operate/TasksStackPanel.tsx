/**
 * **Tasks** — one icon, one panel, three drawers (graph-detail-page.md G33).
 *
 * `Runs` · `Plans` · `Catalogue`, stacked, **with no panel header above them**:
 * the first drawer header is the top of the column, and the breadcrumb already
 * says which panel is open (G16 · G32). Each drawer carries its own search and
 * filter, because the three lists filter on different columns.
 *
 * Read it as one sentence going down the page — a run is an execution of a
 * plan, and a plan is a composition of catalogue entries. Each drawer is the
 * definition of the one above it, which is why they are stacked in one column
 * rather than given three icons, and why they are open at once rather than one
 * at a time: following *this run → the plan it ran → the callable that failed*
 * never leaves the column and never closes what you came from (§3a).
 *
 * **Todos are not here.** A Todo is what a person wrote; it lives under
 * Projects, because a Todo without its project is a to-do list and the project
 * is the thing it is for (PT7). The word *Tasks* in the rail names `TaskRun`s,
 * `TaskPlan`s and the catalogue — never Todos.
 */

import { runsDrawerSection } from "@/pages/graphs-detail/features/operate/RunsDrawer";
import { catalogueDrawerSection } from "@/pages/graphs-detail/features/workflows/CatalogueDrawer";
import { plansDrawerSection } from "@/pages/graphs-detail/features/workflows/PlansDrawer";
import { useTaskDrawerUi } from "@/pages/graphs-detail/shared/TaskDrawer";
import {
	type TasksDrawer,
	useTasksPanel,
} from "@/pages/graphs-detail/shell/useTasksPanel";
import type { JobStatus } from "@/types/datasets";
import { PanelStack } from "@invana/ui";
import { useState } from "react";

export interface TasksStackPanelProps {
	username: string;
	graphSlug: string;
	/** The dataset the inspector's provenance line asked for. */
	selectedDatasetId: string | null;
	onSelectDataset: (id: string | null) => void;
	selectedStepId: string | null;
	onOpenPlanCanvas?: (key: string) => void;
	onOpenAgent?: (agentId: string) => void;
	planExportUrl?: (key: string) => string;
}

export function TasksStackPanel({
	username,
	graphSlug,
	selectedDatasetId,
	onSelectDataset,
	selectedStepId,
	onOpenPlanCanvas,
	onOpenAgent,
	planExportUrl,
}: TasksStackPanelProps) {
	const tasks = useTasksPanel();
	const ui = useTaskDrawerUi();

	// Filters are per drawer and in-memory: they narrow a list, and a narrowed
	// list is not a place — `?drawer=` and the drill-in keys are what a link
	// carries (G31).
	const [runStatus, setRunStatus] = useState<JobStatus | null>(null);
	const [planKind, setPlanKind] = useState("");
	const [planSource, setPlanSource] = useState("");

	// The drawer named by `?drawer=` opens with the height; the other two sit
	// with a little of their list showing, which is what makes the stack read as
	// three lists rather than as an accordion. `PanelStack` reads `defaultSize`
	// at **mount**, so this is the opening split — a deep link lands on the right
	// drawer, and the reader owns the drag after that (G35).
	const size = (d: TasksDrawer) => (tasks.drawer === d ? "60%" : "20%");

	return (
		<PanelStack
			withHandle
			className="h-full"
			headerHeight={30}
			sections={[
				runsDrawerSection({
					username,
					graphSlug,
					ui,
					runId: tasks.runId,
					onOpenRun: tasks.openRun,
					selectedDatasetId,
					onSelectDataset,
					status: runStatus,
					onStatus: setRunStatus,
					defaultSize: size("runs"),
				}),
				plansDrawerSection({
					username,
					graphSlug,
					ui,
					planKey: tasks.planKey,
					onOpenPlan: tasks.openPlan,
					selectedStepId,
					onOpenCanvas: onOpenPlanCanvas,
					onOpenAgent,
					exportUrl: planExportUrl,
					kindFilter: planKind,
					onKindFilter: setPlanKind,
					sourceFilter: planSource,
					onSourceFilter: setPlanSource,
					defaultSize: size("plans"),
				}),
				catalogueDrawerSection({
					ui,
					entryKey: tasks.entryKey,
					onOpenEntry: tasks.openEntry,
					defaultSize: size("catalogue"),
				}),
			]}
		/>
	);
}
