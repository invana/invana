/**
 * A node type's icon: one of the type icon set the canvas ships (`TYPE_ICONS`), the hexagon
 * when none is set. `TypeIconGlyph` draws it (the trees, search, headers); `TypeIconPicker`
 * changes it, saved at once outside the draft (the type card, a type's page);
 * `newTypeIconPicker` is the board's picker while a new type is named.
 *
 * ```tsx
 * <TypeIconGlyph icon={type.icon} className="size-3" />
 * <TypeIconPicker graph="airways" model="AirRoutes" type={type} hue={model.hue} />
 * ```
 */
import {
	type ModellerIconPicker,
	TYPE_ICON_FALLBACK,
	TYPE_ICONS,
} from "@invana/canvas-ui";
import { IconGlyph, IconInput } from "@invana/forms";
import { dataVar } from "@invana/styling/color";
import { ProblemAlert } from "@/app/ProblemAlert";
import { useSetTypeIcon } from "./queries";

const pathOf = (icon: string | null | undefined) =>
	(TYPE_ICONS.find((i) => i.name === icon) ?? TYPE_ICON_FALLBACK).path;

/** A node type's icon, in the current text colour; the hexagon when it has none. */
export function TypeIconGlyph({
	icon,
	className,
}: {
	icon?: string | null;
	className?: string;
}) {
	return <IconGlyph path={pathOf(icon)} className={className} />;
}

/** Picks a node type's icon from the set, or clears it to the hexagon; applies at once. */
export function TypeIconPicker({
	graph,
	model,
	type,
	hue,
}: {
	graph: string;
	model: string;
	type: { key: string; name: string; icon?: string | null };
	hue: number;
}) {
	const setIcon = useSetTypeIcon(graph, model);
	return (
		<div className="flex flex-col gap-1">
			<span className="inline-flex w-fit rounded-control" style={iconTint(hue)}>
				<IconInput
					icons={TYPE_ICONS}
					fallback={TYPE_ICON_FALLBACK}
					clearLabel="Use the hexagon"
					label={`Icon of ${type.name}`}
					searchPlaceholder="Find an icon: place, person, money…"
					value={type.icon ?? undefined}
					onChange={(icon) =>
						setIcon.mutate({ key: type.key, icon: icon ?? null })
					}
					className="border-transparent bg-transparent text-current"
				/>
			</span>
			{setIcon.error ? <ProblemAlert error={setIcon.error} /> : null}
		</div>
	);
}

/** The tint a type's icon sits on: its model's colour, faint. */
export const iconTint = (hue: number) => ({
	color: dataVar(hue),
	background: `color-mix(in srgb, ${dataVar(hue)} 18%, transparent)`,
});

/** The board's picker while a new type is named (`addType.iconPicker`): the set, the hexagon until a pick. */
export function newTypeIconPicker(picker: ModellerIconPicker) {
	return (
		<IconInput
			icons={TYPE_ICONS}
			fallback={TYPE_ICON_FALLBACK}
			clearLabel="Use the hexagon"
			label="Icon of the new type"
			searchPlaceholder="Find an icon: place, person, money…"
			value={picker.value}
			onChange={(icon) => picker.onChange(icon ?? null)}
			onOpenChange={picker.onOpenChange}
			className="h-6.5 px-1 shadow-sm"
		/>
	);
}
