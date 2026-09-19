/**
 * The hand-edit — the correction the prose cannot make
 * ([SK7](docs/for-developers/modules/skills/features/authoring-a-skill.md)).
 *
 * A drawn plan is usually corrected by rewriting the sentence and drawing
 * again. This is for the two cases where that cannot work: the prose is right
 * and the reading is not, and the dead end the planner names — *no entry
 * matches this* is not rewritable, so hand-authoring is what is offered
 * instead (Seams).
 *
 * ## Row-level, and deliberately not a flow editor
 *
 * A person says **which step**, what it is called, and whether a person does it
 * instead. Nothing here draws edges: the engine materialises them from each
 * node's `${steps.X.y}` bindings and the catalogue's `requires`, so an order
 * nobody reviewed is never written down. Authoring a reusable plan is Library ›
 * Plans' surface, and keeping them apart is what stops this growing into a
 * second plan editor ([SK18](docs/for-developers/modules/skills/features/authoring-a-skill.md)).
 *
 * ## What bounds it
 *
 * The **catalogue**, not an agent's envelope — the choices come from the draft
 * read, because a list of step keys written in TypeScript would be a second
 * copy of a closed set Studio cannot see. *May **this** agent call **this**
 * step* is checked where the agent is known: at bind time
 * ([SK28](docs/for-developers/modules/skills/features/authoring-a-skill.md) ·
 * [BN5](docs/for-developers/modules/skills/features/bindings.md)).
 */

import type {
	SkillDraftTaskWrite,
	SkillPlanRead,
	SkillStepChoice,
} from "@/types/skills";
import {
	Input,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import { Badge, Button } from "@invana/ui";
import { Plus, X } from "lucide-react";
import { useState } from "react";

/** The value the picker uses for *a person does this*. A form, not a step. */
const HUMAN = "__human__";

/** One editable row, before it is a `SkillDraftTaskWrite`. */
interface Row {
	/** Stable only for React — the engine mints the sibling key it writes. */
	uid: string;
	step: string;
	title: string;
	sourceSpan: string | null;
	/** Kept verbatim: the editor does not author args, so it must not drop them. */
	args: Record<string, unknown>;
}

let seq = 0;
function uid(): string {
	seq += 1;
	return `row-${seq}`;
}

function rowsOf(plan: SkillPlanRead): Row[] {
	return plan.nodes.map((node) => ({
		uid: uid(),
		step: node.form === "human" ? HUMAN : node.task,
		title: node.label,
		sourceSpan: node.source_span,
		args: node.args ?? {},
	}));
}

function asWrite(row: Row): SkillDraftTaskWrite {
	return row.step === HUMAN
		? {
				form: "human",
				title: row.title,
				source_span: row.sourceSpan,
			}
		: {
				form: "callable",
				step_key: row.step,
				title: row.title,
				// Args are carried through untouched — this surface tunes steps, not
				// bindings, and silently dropping one would change what runs.
				args: row.args,
				source_span: row.sourceSpan,
			};
}

export function SkillPlanEditor({
	plan,
	vocabulary,
	saving,
	error,
	onSave,
	onCancel,
}: {
	plan: SkillPlanRead;
	vocabulary: SkillStepChoice[];
	saving: boolean;
	error: string | null;
	onSave: (tasks: SkillDraftTaskWrite[]) => void;
	onCancel: () => void;
}) {
	const [rows, setRows] = useState<Row[]>(() => rowsOf(plan));

	const set = (uidOf: string, patch: Partial<Row>) =>
		setRows((current) =>
			current.map((row) => (row.uid === uidOf ? { ...row, ...patch } : row)),
		);

	return (
		<div className="space-y-1.5">
			{rows.map((row, index) => {
				const choice = vocabulary.find((v) => v.step_key === row.step);
				return (
					<div key={row.uid} className="flex items-center gap-1.5">
						<span className="w-4 shrink-0 text-right font-mono text-sm text-muted-foreground">
							{index + 1}
						</span>
						<Select
							value={row.step}
							onValueChange={(value) => {
								const picked = vocabulary.find((v) => v.step_key === value);
								set(row.uid, {
									step: value,
									// A title the person has not touched follows the step, so
									// picking a different one does not leave the old name on it.
									title:
										row.title === choice?.label || row.title === ""
											? (picked?.label ?? row.title)
											: row.title,
								});
							}}
						>
							<SelectTrigger className="w-52 shrink-0">
								<SelectValue placeholder="Pick a step" />
							</SelectTrigger>
							<SelectContent>
								<SelectItem value={HUMAN}>a person does this</SelectItem>
								{vocabulary.map((step) => (
									<SelectItem key={step.step_key} value={step.step_key}>
										{step.step_key}
									</SelectItem>
								))}
							</SelectContent>
						</Select>
						<Input
							value={row.title}
							onChange={(e) => set(row.uid, { title: e.target.value })}
							placeholder="What this step's row says"
							className="min-w-0 flex-1"
						/>
						{choice ? (
							<Badge variant="secondary" className="shrink-0">
								{choice.layer}
							</Badge>
						) : null}
						<Button
							size="sm"
							variant="ghost"
							className="h-6 shrink-0 px-1"
							aria-label={`Remove step ${index + 1}`}
							onClick={() =>
								setRows((current) => current.filter((r) => r.uid !== row.uid))
							}
						>
							<X className="size-3" />
						</Button>
					</div>
				);
			})}

			<Button
				size="sm"
				variant="ghost"
				className="h-6 text-sm"
				onClick={() =>
					setRows((current) => [
						...current,
						{ uid: uid(), step: HUMAN, title: "", sourceSpan: null, args: {} },
					])
				}
			>
				<Plus className="size-3" />
				Add a step
			</Button>

			{error ? <p className="text-sm text-destructive">{error}</p> : null}

			<div className="flex items-center gap-1.5 pt-1">
				<Button
					size="sm"
					className="h-7 text-sm"
					disabled={saving}
					onClick={() => onSave(rows.map(asWrite))}
				>
					{saving ? "Saving…" : "Save the plan"}
				</Button>
				<Button
					size="sm"
					variant="ghost"
					className="h-7 text-sm"
					disabled={saving}
					onClick={onCancel}
				>
					Cancel
				</Button>
				<span className="ml-auto text-sm text-muted-foreground">
					saving makes this plan yours — a redraw would then ask first
				</span>
			</div>
		</div>
	);
}
