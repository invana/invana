/**
 * Every panel kind a declared board registers, in one map
 * ([B19](../../../../../docs/for-developers/building-engine/boards-migration.md)).
 *
 * The same argument as [`dashboardIcons`](./dashboardIcons.ts): the spec carries
 * a **string** and the renderer arrives as a prop, so a document stays JSON and
 * the components it names live in one vocabulary rather than five.
 *
 * A **report** is why this map has to exist. A live page registers only its own
 * panels, which is right — it composes them. A frozen reading has no composer
 * and no kind to branch on ([B16](../../../../../docs/for-developers/building-engine/boards-migration.md)):
 * it renders whatever document was kept, so it needs every renderer any document
 * could name. Without this, a saved run report drew *No renderer for panel kind
 * `flow`* where its Gantt had been.
 *
 * **Every renderer here is pure.** Each one draws its own `options` and fetches
 * nothing, which is what makes it safe to mount from a blob: a panel that read
 * its subject would make a report a live page again, which is the one thing a
 * report must not be ([B13](../../../../../docs/for-developers/building-engine/boards-migration.md)).
 */

import { RunLayersPanel } from "@/pages/graphs-detail/features/govern/RunLayersPanel";
import { RunLensPanel } from "@/pages/graphs-detail/features/govern/RunLensPanel";
import { StepTouchPanel } from "@/pages/graphs-detail/features/govern/StepTouchPanel";
import { TaskFlowPanel } from "@/pages/graphs-detail/features/operate/dashboards/TaskFlowPanel";
import { SkillFlowPanel } from "@/pages/graphs-detail/features/skills/dashboards/SkillFlowPanel";

export const DECLARED_PANELS = {
	flow: TaskFlowPanel,
	layers: RunLayersPanel,
	runLens: RunLensPanel,
	stepTouch: StepTouchPanel,
	skillFlow: SkillFlowPanel,
};
