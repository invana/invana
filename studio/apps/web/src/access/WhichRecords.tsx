/**
 * Which records of one node type a policy reaches (AC-2), and one record as a tool call would carry it.
 *
 * | Piece | Shows or edits |
 * |---|---|
 * | `WhichRecords` | the type's conditions ("status is not sealed"), every one holding, and how many records they keep of all the type holds ("· 1,902 of 1,940"); none is all records |
 * | `withoutFilter` | the tabs with one type's conditions on one property dropped |
 * | `RecordPreview` | the first record inside the tabs' Which records, each field at its level: the value, the stand-in it would be sent as, its name and kind, or nothing |
 *
 *     <WhichRecords graph="case-files" type="CaseFiles.Case" properties={props} value={draft} onChange={setDraft} />
 *     <RecordPreview value={draft} types={[{ graph, type }]} />
 *
 * The counts and the record are the engine's (`POST /api/policies/records/count`, `/preview`), before saving.
 */

import {
	Input,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import {
	AccessLevelBadge,
	Badge,
	Button,
	Popover,
	PopoverContent,
	PopoverTrigger,
} from "@invana/ui";
import { ChevronDown, TriangleAlert, X } from "lucide-react";
import { useState } from "react";
import { useProblemWords } from "@/app/Disconnected";
import { Loading } from "@/app/states";
import { StepPanel } from "./parts";
import {
	type Filter,
	type PolicyIn,
	type SealedFilter,
	usePreview,
	useRecordsCount,
	useSealedFilters,
} from "./queries";

const OPS: { value: Filter["op"]; label: string }[] = [
	{ value: "eq", label: "is" },
	{ value: "ne", label: "is not" },
	{ value: "in", label: "is one of" },
	{ value: "contains", label: "contains" },
	{ value: "lt", label: "is below" },
	{ value: "lte", label: "is at most" },
	{ value: "gt", label: "is above" },
	{ value: "gte", label: "is at least" },
];

const NUMBERS = new Set(["int", "float"]);

export interface RecordProperty {
	name: string;
	range: string;
}

/** What the person typed, as the property's value: a number for a number, a list for "is one of". */
function parsed(raw: string, op: Filter["op"], range: string): unknown {
	const one = (v: string) => (NUMBERS.has(range) ? Number(v) : v);
	return op === "in"
		? raw
				.split(",")
				.map((v) => v.trim())
				.filter(Boolean)
				.map(one)
		: one(raw.trim());
}

function words(f: Filter): string {
	const op = OPS.find((o) => o.value === f.op)?.label ?? f.op;
	const value = Array.isArray(f.value) ? f.value.join(", ") : String(f.value);
	return `${f.property} ${op} ${value}`;
}

/** `value` with `type`'s conditions on `property` dropped. */
export function withoutFilter(
	value: PolicyIn,
	s: Pick<SealedFilter, "graph" | "type" | "property">,
): PolicyIn {
	const where =
		value.records.find((r) => r.graph === s.graph && r.type === s.type)
			?.where ?? [];
	return setWhere(
		value,
		s.graph,
		s.type,
		where.filter((f) => f.property !== s.property),
	);
}

/** `value` with `type`'s conditions set to `where`; none drops the row, so the type is all its records. */
function setWhere(
	value: PolicyIn,
	graph: string,
	type: string,
	where: Filter[],
): PolicyIn {
	const rest = value.records.filter(
		(r) => !(r.graph === graph && r.type === type),
	);
	return {
		...value,
		records: where.length ? [...rest, { graph, type, where }] : rest,
	};
}

export function WhichRecords({
	graph,
	type,
	properties,
	value,
	onChange,
}: {
	graph: string;
	/** `Model.Type`, a node type. */
	type: string;
	properties: RecordProperty[];
	value: PolicyIn;
	/** Left out: read-only. */
	onChange?: (next: PolicyIn) => void;
}) {
	const problemWords = useProblemWords();
	const where =
		value.records.find((r) => r.graph === graph && r.type === type)?.where ??
		[];
	const count = useRecordsCount(graph, type, where);
	const sealed = (useSealedFilters(value).data ?? [])
		.filter((s) => s.graph === graph && s.type === type)
		.map((s) => s.property);
	const [property, setProperty] = useState("");
	const [op, setOp] = useState<Filter["op"]>("eq");
	const [raw, setRaw] = useState("");
	const range = properties.find((p) => p.name === property)?.range ?? "string";

	const add = () => {
		if (!onChange || !property || !raw.trim()) return;
		onChange(
			setWhere(value, graph, type, [
				...where,
				{ property, op, value: parsed(raw, op, range) },
			]),
		);
		setRaw("");
	};

	const summary =
		where.length === 0
			? "all records"
			: `${where.map(words).join(" and ")}${
					sealed.length
						? ` · ${sealed.join(", ")} ${sealed.length === 1 ? "is" : "are"} Sealed`
						: count.data
							? ` · ${count.data.matched.toLocaleString()} of ${count.data.total.toLocaleString()}`
							: ""
				}`;
	if (!onChange)
		return (
			<span className={sealed.length ? "text-sm text-warning" : "text-sm"}>
				{summary}
			</span>
		);
	return (
		<Popover>
			<PopoverTrigger asChild>
				<button
					type="button"
					aria-label={`Which records of ${type}`}
					className={`inline-flex h-7 max-w-full items-center gap-1.5 rounded-control border bg-background px-2.5 text-sm ${sealed.length ? "border-warning text-warning" : ""}`}
				>
					{sealed.length > 0 && (
						<TriangleAlert className="size-3 shrink-0" aria-hidden />
					)}
					<span className="truncate">{summary}</span>
					<ChevronDown
						className="size-3 shrink-0 text-muted-foreground"
						aria-hidden
					/>
				</button>
			</PopoverTrigger>
			<PopoverContent align="start" className="flex w-[420px] flex-col gap-2">
				<span className="text-muted-foreground text-sm">
					Which records of {type} it reaches; every condition holds.
				</span>
				<div className="flex flex-wrap items-center gap-2 text-sm">
					{where.length === 0 && <span>all records</span>}
					{where.map((f, i) => (
						<Badge
							// biome-ignore lint/suspicious/noArrayIndexKey: conditions are positional
							key={i}
							variant="soft"
							size="sm"
							tone={sealed.includes(f.property) ? "warning" : undefined}
							className="gap-1 font-mono"
						>
							{words(f)}
							{
								<button
									type="button"
									aria-label={`Drop ${words(f)}`}
									onClick={() =>
										onChange(
											setWhere(
												value,
												graph,
												type,
												where.filter((_, j) => j !== i),
											),
										)
									}
								>
									<X className="size-3" />
								</button>
							}
						</Badge>
					))}
				</div>
				{count.isError && (
					<span role="alert" className="text-destructive text-sm">
						{problemWords(count.error)}
					</span>
				)}
				{
					<div className="flex flex-wrap items-center gap-2">
						<Select value={property} onValueChange={setProperty}>
							<SelectTrigger
								aria-label={`Which records of ${type}: property`}
								className="w-40"
							>
								<SelectValue placeholder="+ Condition" />
							</SelectTrigger>
							<SelectContent>
								{properties.map((p) => (
									<SelectItem key={p.name} value={p.name}>
										{p.name}
									</SelectItem>
								))}
							</SelectContent>
						</Select>
						{property && (
							<>
								<Select
									value={op}
									onValueChange={(v) => setOp(v as Filter["op"])}
								>
									<SelectTrigger
										aria-label={`Which records of ${type}: how`}
										className="w-32"
									>
										<SelectValue />
									</SelectTrigger>
									<SelectContent>
										{OPS.map((o) => (
											<SelectItem key={o.value} value={o.value}>
												{o.label}
											</SelectItem>
										))}
									</SelectContent>
								</Select>
								<Input
									aria-label={`Which records of ${type}: value`}
									className="w-48"
									placeholder={op === "in" ? "a, b, c" : range}
									value={raw}
									onChange={(e) => setRaw(e.target.value)}
									onKeyDown={(e) => e.key === "Enter" && add()}
								/>
								<Button size="sm" variant="outline" onClick={add}>
									Add
								</Button>
							</>
						)}
					</div>
				}
			</PopoverContent>
		</Popover>
	);
}

/** One field of the previewed record, in words: what a tool call would carry of it. */
function carried(f: {
	field: string;
	range: string;
	level: string;
	value?: unknown;
}): string {
	if (f.level === "sealed")
		return "not sent; its reads can't filter, sort or count on it";
	if (f.level === "hidden") return "not sent, not even its name";
	if (f.level === "metadata_only") return `${f.field}: ${f.range}`;
	return f.value == null ? "—" : String(f.value);
}

export function RecordPreview({
	value,
	types,
	agent,
}: {
	value: PolicyIn;
	/** The node types the policy covers, by Graph. */
	types: { graph: string; type: string }[];
	/** An agent the policy is the job of: the title says it is what that agent gets. */
	agent?: string;
}) {
	const problemWords = useProblemWords();
	const [picked, setPicked] = useState(0);
	const at = types[Math.min(picked, types.length - 1)];
	const preview = usePreview(value, at?.graph ?? "", at?.type ?? "");
	if (!at) return null;
	const name = at.type.split(".").pop();
	return (
		<StepPanel
			title={`${/^[aeiou]/i.test(name ?? "") ? "An" : "A"} ${name} record, ${agent ? `as ${agent} gets it` : "as a tool call carries it"}`}
			aside={
				types.length > 1 && (
					<Select
						value={String(picked)}
						onValueChange={(v) => setPicked(Number(v))}
					>
						<SelectTrigger aria-label="Preview a type" className="w-44">
							<SelectValue />
						</SelectTrigger>
						<SelectContent>
							{types.map((t, i) => (
								<SelectItem key={`${t.graph}-${t.type}`} value={String(i)}>
									{t.graph} › {t.type}
								</SelectItem>
							))}
						</SelectContent>
					</Select>
				)
			}
		>
			{preview.isError ? (
				<p role="alert" className="text-destructive text-sm">
					{problemWords(preview.error)}
				</p>
			) : !preview.data ? (
				<Loading />
			) : preview.data.key == null ? (
				<p className="text-muted-foreground text-sm">
					No {name} record is inside its Which records.
				</p>
			) : (
				<dl className="flex flex-col">
					{preview.data.fields.map((f) => (
						<div
							key={f.field}
							className="grid grid-cols-[110px_minmax(0,1fr)_auto] items-center gap-2 border-b py-1.5 last:border-b-0"
						>
							<dt className="truncate text-muted-foreground text-sm">
								{f.field}
							</dt>
							<dd className="truncate font-mono">{carried(f)}</dd>
							<dd>
								<AccessLevelBadge level={f.level} />
							</dd>
						</div>
					))}
				</dl>
			)}
		</StepPanel>
	);
}
