/**
 * A model's colour is the engine's `hue`, its slot (1 to 8) in the theme's
 * categorical ramp: picked when the model is made (the free slot by default)
 * and changed by its owner at any time, outside its versions. A place holding
 * the model reads `model.hue`; a place that knows only its name asks
 * `useHues`, which reads the Graph's model list. `hueSlots` and `freeHue` feed
 * the colour pickers (New model, a model's page).
 */
import type { PaletteSlot } from "@invana/forms";
import { dataVar } from "@invana/styling/color";
import { useCallback } from "react";
import { useModels } from "./queries";

/** The palette's slots. */
const SLOTS = [1, 2, 3, 4, 5, 6, 7, 8];

/** The slot a new model gets: one no model holds, else the one fewest hold, the lowest of those (the engine's rule). */
export function freeHue(models: readonly { hue: number }[]): number {
	const held = (slot: number) => models.filter((m) => m.hue === slot).length;
	return SLOTS.reduce(
		(best, slot) => (held(slot) < held(best) ? slot : best),
		1,
	);
}

/** The 8 slots for a picker, each naming the models that hold it and faded while one does. */
export function hueSlots(
	models: readonly { name: string; hue: number }[],
): PaletteSlot[] {
	return SLOTS.map((slot) => {
		const names = models.filter((m) => m.hue === slot).map((m) => m.name);
		return {
			value: slot,
			color: dataVar(slot),
			label: `Colour ${slot}`,
			...(names.length ? { note: names.join(", "), dimmed: true } : {}),
		};
	});
}

/** The hue of each of `graph`'s models by name; slot 1 until the list is read. */
export function useHues(graph: string): (model: string) => number {
	const models = useModels(graph).data;
	return useCallback(
		(name: string) => models?.find((m) => m.name === name)?.hue ?? 1,
		[models],
	);
}
