/**
 * A board's Story as canvas-ui's `BoardStory` plays it: the engine's side of it.
 *
 * The stored story (captions, panels, cameras) and the board's read (each step's figures and lit
 * records) become neutral steps: the caption with the engine's figures, the panel in focus, the
 * canvas to light. A step whose records are gone says so. The engine owns every id and number; this
 * places them.
 */
import { NarrativeBlock } from "@invana/blocks";
import type { BoardStoryStep } from "@invana/canvas-ui/boards";
import type { BoardOut, BoardRead, Story } from "./queries";
import { canvasRef, figuresFor } from "./toKit";

/** What the page draws while a step shows: the panel in focus and the records lit in it. */
export interface StoryFocus {
	panel: string;
	lit: string[];
}

/** The steps, and each step's lit record ids (the page places them in a table or bar chart). */
export function storySteps(
	board: BoardOut,
	read: BoardRead,
	story: Story,
): { steps: BoardStoryStep[]; lit: Map<string, string[]> } {
	const panels = board.spec.rows.flatMap((r) => r.panels);
	const lit = new Map<string, string[]>();
	const steps = story.steps.map((s): BoardStoryStep => {
		const sr = read.story?.steps.find((x) => x.step === s.id);
		const ids = sr?.status === "ok" ? (sr.lit?.ids ?? []) : [];
		lit.set(s.id, ids);
		const on = panels.find((p) => p.id === s.panel);
		return {
			id: s.id,
			title: on?.title || s.panel,
			narration: (
				<>
					<NarrativeBlock
						spec={figuresFor(s.caption, sr?.refs ?? [], panels, read)}
					/>
					{sr?.status === "gone" && (
						<p className="text-muted-foreground mt-1 text-sm">
							The records this step lit are gone since the last read.
						</p>
					)}
				</>
			),
			panel: s.panel,
			...(on?.kind === "canvas" || on?.kind === "map"
				? {
						canvas: {
							canvasId: canvasRef(board.id, s.panel),
							ids,
							...(s.camera ? { camera: s.camera } : {}),
						},
					}
				: {}),
		};
	});
	return { steps, lit };
}
