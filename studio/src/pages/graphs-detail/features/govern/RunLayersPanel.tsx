/**
 * R1 · the run in six bands — the one panel kind `@invana/dashboard` does not
 * ship, registered as `layers` beside Studio's `flow`.
 *
 * *As someone reading an answer I am about to act on, I want to see which
 * participants each step engaged and which ones it was refused, in the order it
 * happened, so that "what grounded this" is a drawing rather than a log I
 * reconstruct.*
 *
 * Three things here are the design:
 *
 * - **A refusal is struck in place, never filtered out.** It keeps its column,
 *   so `seq` order still reads and the cell cannot be mistaken for a step that
 *   never got there. That is the kit's own behaviour; this file's part is to
 *   pass refusals through rather than dropping them on the way in.
 * - **A layer nothing touched renders dark, not hidden.** All six bands are
 *   always passed, because *the run never went near a third party* and *this
 *   surface does not show third parties* are different facts about a run.
 * - **The spine is a band like the rest.** `agent` is the runtime doing the
 *   participating rather than being a participant, so it is drawn and never
 *   governed — a rule that denied it would deny the run its own dispatches.
 */

import type { TouchesResponse } from "@/types/govern";
import type { PanelRendererProps } from "@invana/dashboard";
import {
	type Band,
	type Layer,
	LayerStrip,
	type Step,
	layerLabel,
} from "@invana/ui";

/** Every layer, spine last — the order the bands are read in. */
const BANDS: Layer[] = [
	"graph_data",
	"llm",
	"third_party",
	"cache",
	"human",
	"agent",
];

export interface LayersOptions {
	bands: Band[];
	steps: Step[];
	selectedStep?: string | null;
	/** Emitted with `{ itemId }` when a column is picked — opens that step. */
	selectAction?: string;
}

/** The registry type argument the run composer is parametrised by. */
export type WithLayers = { layers: LayersOptions };

export function RunLayersPanel({
	options,
	onAction,
}: PanelRendererProps<LayersOptions>) {
	const { bands, steps, selectedStep, selectAction } = options;

	if (!steps.length) {
		return (
			// Not an empty grid. *Nothing was recorded* and *nothing was touched*
			// are different facts, and a grid of blank cells says the second one
			// while meaning the first.
			<p className="p-3 text-meta text-muted-foreground">
				No touches were recorded for this run. A run that opened before its
				Graph had a lens keeps its answer and its trace; what it engaged is not
				part of them.
			</p>
		);
	}

	return (
		<LayerStrip
			bands={bands}
			steps={steps}
			selectedStep={selectedStep ?? undefined}
			onSelectStep={
				selectAction
					? (stepId) => onAction(selectAction, { itemId: stepId })
					: undefined
			}
		/>
	);
}

/**
 * The ledger, as the strip reads it — one column per step, in `seq` order.
 *
 * Steps are derived from the touches rather than from the trace's tasks: a
 * touch carries the `seq` it was projected from (GV20), and a step that
 * engaged nothing has no column because it has nothing to draw in one.
 */
export function layersOptions(
	touches: TouchesResponse | undefined,
	opts: { selectedStep?: string | null; selectAction?: string } = {},
): LayersOptions {
	const items = [...(touches?.items ?? [])].sort((a, b) => a.seq - b.seq);

	const steps: Step[] = [];
	const index = new Map<string, Step>();
	for (const touch of items) {
		const key = touch.step_key ?? `seq-${touch.seq}`;
		let step = index.get(key);
		if (!step) {
			step = { id: key, label: key, seq: touch.seq, touches: [] };
			index.set(key, step);
			steps.push(step);
		}
		step.touches.push({
			layer: touch.layer as Layer,
			direction: touch.direction,
			address: touch.address,
			ruleMatched: touch.rule_matched ?? undefined,
		});
	}

	const counts = new Map<Layer, number>();
	for (const touch of items) {
		const layer = touch.layer as Layer;
		counts.set(layer, (counts.get(layer) ?? 0) + 1);
	}

	return {
		bands: BANDS.map((layer) => ({
			layer,
			// The label carries the count so a dark band says *nothing touched*
			// rather than leaving the reader to infer it from empty cells.
			label: `${layerLabel[layer]} · ${counts.get(layer) ?? 0}`,
		})),
		steps,
		selectedStep: opts.selectedStep,
		selectAction: opts.selectAction,
	};
}
