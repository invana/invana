/**
 * The World dialog's third tab, **Conditions**: per shown type, a tree of All
 * and Any groups of filters its elements must pass, beside its time and place
 * fields. Each type with a condition is a section with how many of its records
 * are left, as the engine counts the draft; a type is added from the menu
 * under them.
 */
import { type Condition, ConditionBuilder } from "@invana/forms";
import {
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from "@invana/ui";
import { Plus, X } from "lucide-react";
import { conditionProperties } from "./conditions";
import type { Draft, ShownType } from "./worldDraft";

export function WorldConditionsTab({
	draft,
	update,
	shown,
	left,
}: {
	draft: Draft;
	update: (patch: Partial<Draft>) => void;
	shown: ShownType[];
	/** Per node type, `Model.type`, the engine's "x of y" count of its records left; missing while counting. */
	left: Record<string, string>;
}) {
	const set = (name: string, c: Condition | null) => {
		const { [name]: _, ...others } = draft.conditions;
		update({ conditions: c ? { ...others, [name]: c } : others });
	};
	const conditioned = shown.filter(
		(t) => `${t.model}.${t.name}` in draft.conditions,
	);
	const open = shown.filter(
		(t) =>
			!(`${t.model}.${t.name}` in draft.conditions) &&
			conditionProperties(t.shape.properties).length > 0,
	);

	return (
		<div className="flex flex-col gap-3.5">
			<p className="text-muted-foreground text-sm">
				A type with conditions keeps only the records that pass them, on every
				read in this World, together with its time and place fields. Types with
				none are not filtered by them.
			</p>
			{conditioned.map((t) => {
				const name = `${t.model}.${t.name}`;
				const label = `${t.model} · ${t.name}`;
				return (
					<section
						key={name}
						aria-label={`Conditions on ${label}`}
						className="flex flex-col gap-2.5 rounded-control border bg-background px-3.5 py-3"
					>
						<div className="flex items-center gap-2">
							<span className="font-semibold">{label}</span>
							<span className="text-muted-foreground text-sm">
								{t.kind === "node"
									? "node type"
									: "edge type · an edge passes when it holds and both its ends are in the World"}
							</span>
							<span className="grow" />
							{left[name] && (
								<span className="text-muted-foreground text-sm">
									{left[name]}
								</span>
							)}
							<Button
								type="button"
								variant="ghost"
								size="icon-sm"
								aria-label={`Remove the conditions on ${label}`}
								title={`Remove the conditions on ${label}`}
								onClick={() => set(name, null)}
							>
								<X />
							</Button>
						</div>
						<ConditionBuilder
							label={`${t.name} conditions`}
							properties={conditionProperties(t.shape.properties)}
							value={draft.conditions[name]}
							onChange={(c) => set(name, c)}
						/>
					</section>
				);
			})}
			{open.length > 0 && (
				<DropdownMenu>
					<DropdownMenuTrigger asChild>
						<Button type="button" variant="outline" size="sm" className="w-fit">
							<Plus /> Add conditions on a type
						</Button>
					</DropdownMenuTrigger>
					<DropdownMenuContent align="start">
						{open.map((t) => {
							const first = conditionProperties(t.shape.properties)[0];
							return (
								<DropdownMenuItem
									key={`${t.model}.${t.name}`}
									onSelect={() =>
										set(`${t.model}.${t.name}`, {
											all: [
												{ property: first.name, op: first.ops[0], value: "" },
											],
										})
									}
								>
									{t.model} · {t.name}
									<span className="text-muted-foreground">{t.kind} type</span>
								</DropdownMenuItem>
							);
						})}
					</DropdownMenuContent>
				</DropdownMenu>
			)}
			{shown.length === 0 && (
				<p className="text-muted-foreground text-sm">
					Pick the models this World sees first.
				</p>
			)}
		</div>
	);
}
