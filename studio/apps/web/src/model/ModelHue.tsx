/**
 * A model's colour, changed where it is named: the dot before the model's name opens the
 * theme's 8 colours, each naming the models that hold it. A pick applies at once, outside
 * the draft, and shows wherever the model is drawn.
 *
 * ```tsx
 * <ModelHue graph="airways" model={model} />
 * ```
 */
import { PaletteSlotPicker } from "@invana/forms";
import { dataVar } from "@invana/styling/color";
import { Popover, PopoverContent, PopoverTrigger } from "@invana/ui";
import { useState } from "react";
import { ProblemAlert } from "@/app/ProblemAlert";
import { hueSlots } from "./hues";
import { type ModelSummary, useModels, useSetModelHue } from "./queries";

export function ModelHue({
	graph,
	model,
}: {
	graph: string;
	model: Pick<ModelSummary, "name" | "hue">;
}) {
	const [open, setOpen] = useState(false);
	const models = useModels(graph).data ?? [];
	const setHue = useSetModelHue(graph);
	return (
		<Popover open={open} onOpenChange={setOpen}>
			<PopoverTrigger asChild>
				<button
					type="button"
					aria-label={`Colour of ${model.name}: colour ${model.hue}. Change it`}
					title="Change the colour"
					className="flex size-6 shrink-0 items-center justify-center rounded-full border border-border hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
				>
					<span
						aria-hidden
						className="size-3 rounded-full"
						style={{ background: dataVar(model.hue) }}
					/>
				</button>
			</PopoverTrigger>
			<PopoverContent align="start" className="flex w-75 flex-col gap-2 p-3">
				<span className="font-semibold">Colour for {model.name}</span>
				<PaletteSlotPicker
					slots={hueSlots(models)}
					value={model.hue}
					layout="list"
					label={`Colour for ${model.name}`}
					onChange={(hue) =>
						setHue.mutate(
							{ model: model.name, hue },
							{ onSuccess: () => setOpen(false) },
						)
					}
				/>
				{setHue.error ? <ProblemAlert error={setHue.error} /> : null}
				<p className="border-t border-border pt-2 text-xs text-muted-foreground">
					Shown on every board, frame, chip, the trees and a World's Lens, at
					once. Not part of the draft: it changes no version.
				</p>
			</PopoverContent>
		</Popover>
	);
}
