/**
 * New World and Edit World, one modal: its name, description, the models it
 * sees and, under each seen model, the node and edge types it hides and, for
 * each type it shows, the property its time, position and region filters read.
 * The types listed are the model's active version, the only one a World reads;
 * the engine offers each type's candidates and a suggested pick. The window, box
 * and regions appear once a type has a field for them.
 */
import {
	Checkbox,
	Input,
	Label,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
	Switch,
	Textarea,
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
import { type FormEvent, useState } from "react";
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

/** The time, position and region choices of one type, as select values and the fields each stands for. */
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
	const position: [string, string, WorldField["field"][], string[]][] = [];
	const lats =
		c.suggested.lat && c.suggested.lon ? [c.suggested.lat] : (o.lat ?? []);
	const lons =
		c.suggested.lat && c.suggested.lon ? [c.suggested.lon] : (o.lon ?? []);
	for (const lat of lats)
		for (const lon of lons)
			if (lat !== lon)
				position.push([
					`pair:${lat}:${lon}`,
					`${lat}, ${lon}`,
					["lat", "lon"],
					[lat, lon],
				]);
	const region: [string, string, WorldField["field"][], string[]][] = (
		o.region ?? []
	).map((p) => [`region:${p}`, p, ["region"], [p]]);
	return { time, position, region };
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
		<div className="grid grid-cols-[1fr_repeat(3,8.5rem)] items-center gap-2 text-sm">
			<span id={id} className="truncate">
				{c.type} <span className="text-muted-foreground">{c.kind} type</span>
			</span>
			{(["time", "position", "region"] as const).map((group) => (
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
	const [name, setName] = useState(world?.name ?? "");
	const [description, setDescription] = useState(world?.description ?? "");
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
	const [bbox, setBbox] = useState<string[]>(
		world?.bbox?.map(String) ?? ["", "", "", ""],
	);
	const [regions, setRegions] = useState(world?.regions.join(", ") ?? "");
	const [includeMissing, setIncludeMissing] = useState(
		world?.include_missing ?? false,
	);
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

	const submit = (event: FormEvent) => {
		event.preventDefault();
		const box = bbox.map(Number);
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
			bbox: has("lat") && bbox.every((v) => v.trim() !== "") ? box : null,
			regions: has("region")
				? regions
						.split(",")
						.map((r) => r.trim())
						.filter(Boolean)
				: [],
			include_missing: includeMissing,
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
	};

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="sm:max-w-2xl">
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>
							{world ? `Edit ${world.name}` : `New World in ${graph}`}
						</DialogTitle>
						<DialogDescription>
							A World sees the models you tick and nothing else, less the types
							you hide. Every read of {graph}'s data runs in a World.
						</DialogDescription>
					</DialogHeader>

					<div className="grid gap-3">
						<div className="grid gap-1.5">
							<Label htmlFor="world-name">Name</Label>
							<Input
								id="world-name"
								value={name}
								onChange={(e) => setName(e.target.value)}
								placeholder="operations"
								aria-describedby="world-name-hint"
								autoFocus
							/>
							<p id="world-name-hint" className="text-muted-foreground text-sm">
								Lowercase letters, digits, _ and -.
							</p>
						</div>
						<div className="grid gap-1.5">
							<Label htmlFor="world-description">Description</Label>
							<Textarea
								id="world-description"
								value={description}
								onChange={(e) => setDescription(e.target.value)}
								placeholder="Who works in this World, and on what"
							/>
						</div>
					</div>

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

					{(has("time", "time_start") || has("lat") || has("region")) && (
						<div className="grid gap-3 rounded-control border p-3">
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
							{has("lat") && (
								<div className="grid grid-cols-4 gap-2">
									{["South", "West", "North", "East"].map((edge, i) => (
										<div key={edge} className="grid gap-1.5">
											<Label htmlFor={`world-${edge}`}>{edge}</Label>
											<Input
												id={`world-${edge}`}
												type="number"
												step="any"
												value={bbox[i]}
												onChange={(e) =>
													setBbox((now) =>
														now.map((v, j) => (j === i ? e.target.value : v)),
													)
												}
											/>
										</div>
									))}
								</div>
							)}
							{has("region") && (
								<div className="grid gap-1.5">
									<Label htmlFor="world-regions">Regions</Label>
									<Input
										id="world-regions"
										value={regions}
										onChange={(e) => setRegions(e.target.value)}
										placeholder="GB, IE"
									/>
								</div>
							)}
							<div className="flex items-center gap-2 text-sm">
								<Switch
									id="world-missing"
									checked={includeMissing}
									onCheckedChange={setIncludeMissing}
								/>
								<Label htmlFor="world-missing">
									Keep items with no value in a filtered field
								</Label>
							</div>
							<p className="text-muted-foreground text-sm">
								The window is in UTC and covers whole days. A type with no field
								is not filtered.
							</p>
						</div>
					)}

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
				</form>
			</DialogContent>
		</Dialog>
	);
}
