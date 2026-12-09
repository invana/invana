/**
 * The World dialog's first tab, **Models and types**: the World's name and
 * description, the models it sees and, under each seen model, the node and edge
 * types it hides. The types listed are the model's active version, the only one
 * a World reads.
 */
import { Checkbox, Input, Label, Textarea } from "@invana/forms";
import { Eyebrow, Spinner } from "@invana/ui";
import type { ReactNode } from "react";
import type { ModelInfo } from "./queries";
import { type Draft, type Hidden, sameType } from "./worldDraft";

/** A label on the left, its control on the right, as every tab of the dialog lays out its fields. */
export function FieldLine({
	label,
	htmlFor,
	children,
}: {
	label: string;
	htmlFor?: string;
	children: ReactNode;
}) {
	return (
		<div className="grid grid-cols-[160px_1fr] items-start gap-4">
			<Label htmlFor={htmlFor} className="pt-1.5 text-muted-foreground">
				{label}
			</Label>
			<div className="flex min-w-0 flex-col gap-1">{children}</div>
		</div>
	);
}

export function WorldModelsTab({
	draft,
	update,
	published,
	loading,
}: {
	draft: Draft;
	update: (patch: Partial<Draft>) => void;
	published: ModelInfo[];
	loading: boolean;
}) {
	const see = (model: string, on: boolean) =>
		update(
			on
				? { models: [...draft.models, model] }
				: {
						models: draft.models.filter((m) => m !== model),
						hidden: draft.hidden.filter((h) => h.model !== model),
						fields: draft.fields.filter((f) => f.model !== model),
					},
		);
	const hide = (h: Hidden, on: boolean) =>
		update(
			on
				? {
						hidden: [...draft.hidden, h],
						fields: draft.fields.filter((f) => !sameType(h)(f)),
					}
				: { hidden: draft.hidden.filter((x) => !sameType(h)(x)) },
		);

	return (
		<div className="flex flex-col gap-3">
			<FieldLine label="Name" htmlFor="world-name">
				<Input
					id="world-name"
					inputSize="sm"
					className="w-80"
					value={draft.name}
					placeholder="operations"
					onChange={(e) => update({ name: e.target.value })}
				/>
				<span className="text-muted-foreground text-sm">
					Lowercase letters, digits, _ and -.
				</span>
			</FieldLine>
			<FieldLine label="Description" htmlFor="world-description">
				<Textarea
					id="world-description"
					rows={2}
					value={draft.description}
					placeholder="Who works in this World, and on what"
					onChange={(e) => update({ description: e.target.value })}
				/>
			</FieldLine>
			<FieldLine label="Models it sees">
				{loading && <Spinner />}
				{!loading && published.length === 0 && (
					<p className="text-muted-foreground text-sm">
						No published models yet.
					</p>
				)}
				{published.map((m) => {
					const seen = draft.models.includes(m.name);
					const types = [
						...(m.active_version?.node_types ?? []).map((t) => ({
							name: t.name,
							kind: "node type",
						})),
						...(m.active_version?.edge_types ?? []).map((e) => ({
							name: e.name,
							kind: "edge type",
						})),
					];
					return (
						<div
							key={m.id}
							className="flex flex-col gap-1 rounded-control border bg-background px-3 py-2"
						>
							<div className="flex min-h-7 items-center gap-2">
								<Checkbox
									id={`see-${m.name}`}
									checked={seen}
									onCheckedChange={(on) => see(m.name, on === true)}
								/>
								<Label
									htmlFor={`see-${m.name}`}
									className="flex-1 font-semibold"
								>
									{m.name}
								</Label>
								<span className="text-muted-foreground text-sm">
									v{m.active} · {types.length} types
								</span>
							</div>
							{seen && types.length > 0 && (
								<div className="ml-6 flex flex-col gap-0.5">
									<Eyebrow>Hide</Eyebrow>
									{types.map((t) => {
										const h = { model: m.name, type: t.name };
										const id = `hide-${m.name}-${t.name}`;
										return (
											<div key={id} className="flex min-h-7 items-center gap-2">
												<Checkbox
													id={id}
													checked={draft.hidden.some(sameType(h))}
													onCheckedChange={(on) => hide(h, on === true)}
												/>
												<Label htmlFor={id} className="flex-1 font-normal">
													{t.name}
												</Label>
												<span className="text-muted-foreground text-sm">
													{t.kind}
												</span>
											</div>
										);
									})}
								</div>
							)}
						</div>
					);
				})}
				<span className="text-muted-foreground text-sm">
					A model added later is unseen until it is ticked here. Hiding a node
					type also hides its edge types and stitches.
				</span>
			</FieldLine>
		</div>
	);
}
