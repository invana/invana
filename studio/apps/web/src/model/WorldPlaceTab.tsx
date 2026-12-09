/**
 * The World dialog's second tab, **Time and place**: per shown type the
 * property its time and region filters read (the engine offers the candidates
 * by range and names a likely pick), then the window, the box and the regions,
 * and whether an item with no value in a filtered field is kept. The window
 * shows once a type has a time field and the regions once one has a region
 * field; the box reads each node type's own geo, so it is always offered.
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
} from "@invana/forms";
import { Badge, Eyebrow, Spinner } from "@invana/ui";
import type { FieldCandidates, WorldField } from "./queries";
import { type Draft, hasField, type ShownType, sameType } from "./worldDraft";

const NONE = "none";
type Choice = {
	value: string;
	label: string;
	fields: WorldField["field"][];
	props: string[];
};

/** The time and region choices of one type, each the fields it sets and the properties they read. */
function choices(c: FieldCandidates): Record<"time" | "region", Choice[]> {
	const time: Choice[] = (c.options.time ?? []).map((p) => ({
		value: `point:${p}`,
		label: p,
		fields: ["time"],
		props: [p],
	}));
	const { time_start: start, time_end: end } = c.suggested;
	if (start && end)
		time.push({
			value: `period:${start}:${end}`,
			label: `${start} → ${end}`,
			fields: ["time_start", "time_end"],
			props: [start, end],
		});
	const region: Choice[] = (c.options.region ?? []).map((p) => ({
		value: `region:${p}`,
		label: p,
		fields: ["region"],
		props: [p],
	}));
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
	const mine = fields.filter(sameType(c));
	const others = fields.filter((f) => !sameType(c)(f));
	const options = choices(c);
	const current = (group: keyof typeof options) =>
		options[group].find((o) =>
			o.fields.every((k, i) =>
				mine.some((f) => f.field === k && f.property === o.props[i]),
			),
		);
	const suggested = (o: Choice | undefined) =>
		o?.fields.every((k, i) => c.suggested[k] === o.props[i]) ?? false;
	const pick = (group: keyof typeof options, value: string) => {
		const kinds = new Set(options[group].flatMap((o) => o.fields));
		const chosen = options[group].find((o) => o.value === value);
		onChange([
			...others,
			...mine.filter((f) => !kinds.has(f.field)),
			...(chosen?.fields.map((field, i) => ({
				model: c.model,
				type: c.type,
				field,
				property: chosen.props[i],
			})) ?? []),
		]);
	};
	return (
		<div className="grid grid-cols-[220px_260px_220px] items-center gap-3 border-b py-1.5">
			<span className="truncate">
				<span className="font-semibold">{c.type}</span>{" "}
				<span className="text-muted-foreground text-sm">{c.model}</span>
			</span>
			{(["time", "region"] as const).map((group) => {
				const picked = current(group);
				return (
					<span key={group} className="flex items-center gap-1.5">
						<Select
							value={picked?.value ?? NONE}
							onValueChange={(v) => pick(group, v)}
							disabled={options[group].length === 0}
						>
							<SelectTrigger
								triggerSize="sm"
								aria-label={`${c.type} ${group}`}
								className="w-44"
							>
								<SelectValue />
							</SelectTrigger>
							<SelectContent>
								<SelectItem value={NONE}>none</SelectItem>
								{options[group].map((o) => (
									<SelectItem key={o.value} value={o.value}>
										{o.label}
									</SelectItem>
								))}
							</SelectContent>
						</Select>
						{suggested(picked) && (
							<Badge variant="secondary" size="sm">
								suggested
							</Badge>
						)}
					</span>
				);
			})}
		</div>
	);
}

/** One labelled input of the window or the box. */
function Bound({
	label,
	value,
	type,
	onChange,
}: {
	label: string;
	value: string;
	type: "date" | "number";
	onChange: (value: string) => void;
}) {
	const id = `bound-${label.toLowerCase().replace(/\s+/g, "-")}`;
	return (
		<div className="flex flex-col gap-1">
			<Label htmlFor={id} className="text-muted-foreground">
				{label}
			</Label>
			<Input
				id={id}
				type={type}
				step={type === "number" ? "any" : undefined}
				inputSize="sm"
				className="w-32"
				value={value}
				onChange={(e) => onChange(e.target.value)}
			/>
		</div>
	);
}

export function WorldPlaceTab({
	draft,
	update,
	candidates,
	loading,
	shown,
}: {
	draft: Draft;
	update: (patch: Partial<Draft>) => void;
	candidates: FieldCandidates[];
	loading: boolean;
	shown: ShownType[];
}) {
	const rows = candidates.filter((c) =>
		shown.some((t) => t.model === c.model && t.name === c.type),
	);
	const timed = new Set(
		draft.fields
			.filter((f) => f.field !== "region")
			.map((f) => `${f.model}.${f.type}`),
	).size;
	const placed = shown
		.filter((t) => t.kind === "node" && "geo" in t.shape && t.shape.geo)
		.map((t) => t.name);
	const box = (edge: keyof Draft["box"]) => (value: string) =>
		update({ box: { ...draft.box, [edge]: value } });

	return (
		<div className="flex flex-col gap-4">
			<section aria-label="Filter on" className="flex flex-col gap-1">
				<div className="flex items-center gap-2">
					<Eyebrow>Filter on</Eyebrow>
					<span className="text-muted-foreground text-sm">
						per type, the property each filter reads; the engine offers the
						candidates by range and names a likely pick
					</span>
				</div>
				{loading && <Spinner />}
				{!loading && rows.length === 0 && (
					<p className="text-muted-foreground text-sm">
						No type it shows has a date or a text property to filter on.
					</p>
				)}
				{rows.length > 0 && (
					<div className="grid grid-cols-[220px_260px_220px] gap-3 py-1 text-muted-foreground text-sm">
						<span>Type</span>
						<span>Time</span>
						<span>Region</span>
					</div>
				)}
				{rows.map((c) => (
					<FieldRow
						key={`${c.model}.${c.type}`}
						c={c}
						fields={draft.fields}
						onChange={(fields) => update({ fields })}
					/>
				))}
				<span className="text-muted-foreground text-sm">
					A time is one date property (an event) or a start and an end (a
					period, read as overlapping the window). A type with no field is not
					filtered by it.
				</span>
			</section>
			{timed > 0 && (
				<section aria-label="Window" className="flex flex-col gap-1.5">
					<Eyebrow>Window · UTC</Eyebrow>
					<div className="flex items-end gap-3">
						<Bound
							label="Window from"
							type="date"
							value={draft.window.from}
							onChange={(from) => update({ window: { ...draft.window, from } })}
						/>
						<Bound
							label="Window to"
							type="date"
							value={draft.window.to}
							onChange={(to) => update({ window: { ...draft.window, to } })}
						/>
						<span className="pb-1.5 text-muted-foreground text-sm">
							filters the {timed === 1 ? "type" : `${timed} types`} with a time
							field
						</span>
					</div>
				</section>
			)}
			<section aria-label="Box" className="flex flex-col gap-1.5">
				<Eyebrow>Box</Eyebrow>
				<div className="flex flex-wrap items-end gap-3">
					<Bound
						label="South"
						type="number"
						value={draft.box.south}
						onChange={box("south")}
					/>
					<Bound
						label="West"
						type="number"
						value={draft.box.west}
						onChange={box("west")}
					/>
					<Bound
						label="North"
						type="number"
						value={draft.box.north}
						onChange={box("north")}
					/>
					<Bound
						label="East"
						type="number"
						value={draft.box.east}
						onChange={box("east")}
					/>
					<span className="pb-1.5 text-muted-foreground text-sm">
						{placed.length
							? `read from each type's geo: ${placed.join(", ")}`
							: "no type it shows has a geo, so the box filters nothing"}
						; a west east of its east crosses the antimeridian
					</span>
				</div>
			</section>
			<section aria-label="Regions" className="flex flex-col gap-1.5">
				<Eyebrow>Regions</Eyebrow>
				{hasField(draft, "region") ? (
					<Input
						inputSize="sm"
						aria-label="Regions"
						className="w-80"
						placeholder="GB, IE"
						value={draft.regions}
						onChange={(e) => update({ regions: e.target.value })}
					/>
				) : (
					<span className="text-muted-foreground text-sm">
						Shows when a type has a region field: a value in the list passes, as
						GB, IE.
					</span>
				)}
			</section>
			<div className="flex min-h-7 items-center gap-2">
				<Checkbox
					id="include-missing"
					checked={draft.includeMissing}
					onCheckedChange={(on) => update({ includeMissing: on === true })}
				/>
				<Label htmlFor="include-missing" className="font-normal">
					Keep items with no value in a filtered field
				</Label>
			</div>
		</div>
	);
}
