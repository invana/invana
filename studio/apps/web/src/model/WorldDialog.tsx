/**
 * New World and Edit World, one modal: its name, description, the models it
 * sees and, under each seen model, the node and edge types it hides and, for
 * each type it shows, the property its time and region filters read.
 * The types listed are the model's active version, the only one a World reads;
 * the engine offers each type's candidates and a suggested pick. The window and
 * regions appear once a type has a field for them; the box reads each node type's
 * own geo, so it is always offered.
 */
import {
	Checkbox,
	type FieldConfig,
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	Input,
	Label,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
	useForm,
} from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Eyebrow,
	Spinner,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useState } from "react";
import { useNavigate } from "react-router";
import { modelPaths } from "./paths";
import {
	type FieldCandidates,
	useFieldCandidates,
	useGlobalModel,
	useWorldEdit,
	type WorldField,
	type WorldSummary,
} from "./queries";

type Hidden = { model: string; type: string };
const same = (a: Hidden) => (b: Hidden) =>
	a.model === b.model && a.type === b.type;
const NONE = "none";

/** The time and region choices of one type, as select values and the fields each stands for. */
function choices(c: FieldCandidates) {
	const o = c.options;
	const time: [string, string, WorldField["field"][], string[]][] = (
		o.time ?? []
	).map((p) => [`point:${p}`, p, ["time"], [p]]);
	const start = c.suggested.time_start;
	const end = c.suggested.time_end;
	if (start && end)
		time.push([
			`period:${start}:${end}`,
			`${start} → ${end}`,
			["time_start", "time_end"],
			[start, end],
		]);
	const region: [string, string, WorldField["field"][], string[]][] = (
		o.region ?? []
	).map((p) => [`region:${p}`, p, ["region"], [p]]);
	return { time, region };
}

function FieldRow({
	c,
	fields,
	onChange,
}: {
	c: FieldCandidates;
	fields: WorldField[];
	onChange: (fields: WorldField[]) => void;
}) {
	const mine = fields.filter((f) => f.model === c.model && f.type === c.type);
	const others = fields.filter(
		(f) => !(f.model === c.model && f.type === c.type),
	);
	const options = choices(c);
	const current = (group: keyof typeof options) =>
		options[group].find(([, , kinds, props]) =>
			kinds.every((k, i) =>
				mine.some((f) => f.field === k && f.property === props[i]),
			),
		)?.[0] ?? NONE;
	const pick = (group: keyof typeof options, value: string) => {
		const kinds = new Set(options[group].flatMap(([, , k]) => k));
		const kept = mine.filter((f) => !kinds.has(f.field));
		const chosen = options[group].find(([v]) => v === value);
		const added = chosen
			? chosen[2].map((field, i) => ({
					model: c.model,
					type: c.type,
					field,
					property: chosen[3][i],
				}))
			: [];
		onChange([...others, ...kept, ...added]);
	};
	const id = `fields-${c.model}-${c.type}`;
	return (
		<div className="grid grid-cols-[1fr_repeat(2,8.5rem)] items-center gap-2 text-sm">
			<span id={id} className="truncate">
				{c.type} <span className="text-muted-foreground">{c.kind} type</span>
			</span>
			{(["time", "region"] as const).map((group) => (
				<Select
					key={group}
					value={current(group)}
					onValueChange={(v) => pick(group, v)}
					disabled={options[group].length === 0}
				>
					<SelectTrigger aria-label={`${c.type} ${group}`}>
						<SelectValue />
					</SelectTrigger>
					<SelectContent>
						<SelectItem value={NONE}>no {group}</SelectItem>
						{options[group].map(([value, label]) => (
							<SelectItem key={value} value={value}>
								{label}
							</SelectItem>
						))}
					</SelectContent>
				</Select>
			))}
		</div>
	);
}

const day = (at: string | null | undefined) => (at ? at.slice(0, 10) : "");

export function WorldDialog({
	graph,
	world,
	open,
	onOpenChange,
}: {
	graph: string;
	/** The World to edit; left out, the modal creates one. */
	world?: WorldSummary;
	open: boolean;
	onOpenChange: (open: boolean) => void;
}) {
	const navigate = useNavigate();
	const edit = useWorldEdit(graph);
	const global = useGlobalModel(graph);
	const box = world?.bbox;
	const form = useForm<FieldValues>({
		defaultValues: {
			world: {
				name: world?.name ?? "",
				description: world?.description ?? "",
			},
			area: {
				south: box?.[0] ?? "",
				west: box?.[1] ?? "",
				north: box?.[2] ?? "",
				east: box?.[3] ?? "",
				regions: world?.regions.join(", ") ?? "",
				includeMissing: world?.include_missing ?? false,
			},
		},
	});
	const { name, description } = form.watch("world") as {
		name: string;
		description: string;
	};
	const area = form.watch("area") as Record<
		"south" | "west" | "north" | "east",
		number | ""
	> & { regions: string; includeMissing: boolean };
	const [models, setModels] = useState<string[]>(world?.models ?? []);
	const [hidden, setHidden] = useState<Hidden[]>(
		world?.hidden.map(({ model, type }) => ({ model, type })) ?? [],
	);
	const [fields, setFields] = useState<WorldField[]>(
		world?.fields
			.filter((f) => f.ok)
			.map(({ model, type, field, property }) => ({
				model,
				type,
				field,
				property,
			})) ?? [],
	);
	const [windowFrom, setWindowFrom] = useState(day(world?.window_from));
	const [windowTo, setWindowTo] = useState(day(world?.window_to));
	const candidates = useFieldCandidates(graph, models);
	const published = (global.data?.models ?? []).filter((m) => m.active_version);
	const has = (...kinds: WorldField["field"][]) =>
		fields.some((f) => kinds.includes(f.field));

	const see = (model: string, on: boolean) => {
		setModels((now) => (on ? [...now, model] : now.filter((m) => m !== model)));
		if (!on) {
			setHidden((now) => now.filter((h) => h.model !== model));
			setFields((now) => now.filter((f) => f.model !== model));
		}
	};
	const hide = (h: Hidden, on: boolean) => {
		setHidden((now) => (on ? [...now, h] : now.filter((x) => !same(h)(x))));
		if (on) setFields((now) => now.filter((f) => !same(h)(f)));
	};

	const worldFields: FieldConfig[] = [
		{
			name: "name",
			type: "text",
			label: "Name",
			placeholder: "operations",
			description: "Lowercase letters, digits, _ and -.",
			autoFocus: true,
			colSpan: 2,
		},
		{
			name: "description",
			type: "textarea",
			label: "Description",
			placeholder: "Who works in this World, and on what",
			colSpan: 2,
		},
	];
	const areaFields: FieldConfig[] = [
		...(["south", "west", "north", "east"] as const).map(
			(edge): FieldConfig => ({
				name: edge,
				type: "number",
				label: edge[0].toUpperCase() + edge.slice(1),
				step: 0.000001,
			}),
		),
		...(has("region")
			? ([
					{
						name: "regions",
						type: "text",
						label: "Regions",
						placeholder: "GB, IE",
						colSpan: 4,
					},
				] satisfies FieldConfig[])
			: []),
		{
			name: "includeMissing",
			type: "boolean",
			control: "switch",
			label: "Keep items with no value in a filtered field",
			colSpan: 4,
		},
	];

	const submit = form.handleSubmit(() => {
		const edges = [area.south, area.west, area.north, area.east];
		const body = {
			name: name.trim(),
			description,
			models,
			hidden,
			fields,
			window_from:
				has("time", "time_end") && windowFrom
					? `${windowFrom}T00:00:00Z`
					: null,
			window_to:
				has("time", "time_start") && windowTo ? `${windowTo}T23:59:59Z` : null,
			bbox: edges.every((v) => v !== "") ? edges.map(Number) : null,
			regions: has("region")
				? area.regions
						.split(",")
						.map((r) => r.trim())
						.filter(Boolean)
				: [],
			include_missing: area.includeMissing,
		};
		edit.mutate(
			world
				? {
						op: "change",
						world: world.name,
						body: { ...body, set_window: true, set_bbox: true },
					}
				: { op: "create", body },
			{
				onSuccess: (saved) => {
					onOpenChange(false);
					if (saved) navigate(modelPaths.world(graph, saved.name));
				},
			},
		);
	});

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="sm:max-w-2xl">
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>
									{world ? `Edit ${world.name}` : `New World in ${graph}`}
								</DialogTitle>
								<DialogDescription>
									A World sees the models you tick and nothing else, less the
									types you hide. Every read of {graph}'s data runs in a World.
								</DialogDescription>
							</DialogHeader>

							<FormField.ObjectField
								control={form.control}
								name="world"
								fields={worldFields}
								labelPosition="top"
								columns={2}
							/>

							<fieldset className="flex max-h-[42vh] flex-col gap-3 overflow-auto">
								<legend className="pb-1.5 text-sm">Models it sees</legend>
								{global.isPending && <Spinner />}
								{published.length === 0 && !global.isPending && (
									<p className="text-muted-foreground text-sm">
										No published models yet.
									</p>
								)}
								{published.map((m) => {
									const seen = models.includes(m.name);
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
									const filterable = (candidates.data ?? []).filter(
										(c) =>
											c.model === m.name &&
											!hidden.some(same({ model: c.model, type: c.type })),
									);
									return (
										<div key={m.id} className="flex flex-col gap-1.5">
											<div className="flex items-center gap-2 text-sm">
												<Checkbox
													id={`see-${m.name}`}
													checked={seen}
													onCheckedChange={(on) => see(m.name, on === true)}
												/>
												<Label htmlFor={`see-${m.name}`} className="flex-1">
													{m.name}
												</Label>
												<span className="text-muted-foreground">
													v{m.active} · {types.length} types
												</span>
											</div>
											{seen && types.length > 0 && (
												<div className="ml-6 flex flex-col gap-1">
													<Eyebrow>Hide</Eyebrow>
													{types.map((t) => {
														const h = { model: m.name, type: t.name };
														const id = `hide-${m.name}-${t.name}`;
														return (
															<div
																key={id}
																className="flex items-center gap-2 text-sm"
															>
																<Checkbox
																	id={id}
																	checked={hidden.some(same(h))}
																	onCheckedChange={(on) => hide(h, on === true)}
																/>
																<Label htmlFor={id} className="flex-1">
																	{t.name}
																</Label>
																<span className="text-muted-foreground">
																	{t.kind}
																</span>
															</div>
														);
													})}
												</div>
											)}
											{seen && filterable.length > 0 && (
												<div className="ml-6 flex flex-col gap-1.5 pt-1">
													<Eyebrow>Filter on</Eyebrow>
													{filterable.map((c) => (
														<FieldRow
															key={`${c.model}.${c.type}`}
															c={c}
															fields={fields}
															onChange={setFields}
														/>
													))}
												</div>
											)}
										</div>
									);
								})}
							</fieldset>

							{has("time", "time_start") && (
								<div className="grid grid-cols-2 gap-3">
									<div className="grid gap-1.5">
										<Label htmlFor="world-from">Window from</Label>
										<Input
											id="world-from"
											type="date"
											value={windowFrom}
											onChange={(e) => setWindowFrom(e.target.value)}
										/>
									</div>
									<div className="grid gap-1.5">
										<Label htmlFor="world-to">Window to</Label>
										<Input
											id="world-to"
											type="date"
											value={windowTo}
											onChange={(e) => setWindowTo(e.target.value)}
										/>
									</div>
								</div>
							)}

							<FormField.ObjectField
								control={form.control}
								name="area"
								fields={areaFields}
								labelPosition="top"
								columns={4}
							/>
							<p className="text-muted-foreground text-xs">
								The window is in UTC and covers whole days. A type with no field
								is not filtered. The box reads each node type's geo, set on the
								type; a type without one is not filtered by it.
							</p>

							{edit.error && (
								<p role="alert" className="text-destructive text-sm">
									{problemMessage(edit.error)}
								</p>
							)}
							<DialogFooter>
								<Button
									type="button"
									variant="outline"
									onClick={() => onOpenChange(false)}
								>
									Cancel
								</Button>
								<Button type="submit" disabled={!name.trim() || edit.isPending}>
									{world ? "Save" : "Create World"}
								</Button>
							</DialogFooter>
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
