/**
 * A node type's records, in key order, as the engine reads them inside the
 * default World: a column per property the type declares and the Source (the
 * load that last stamped it); search by the key or the first text property; a
 * `property = value` filter; previous and next by key. The total is the
 * engine's, with when it counted, beside the filters. Load into this type opens
 * Upload; with no records, the empty state offers Upload a file and Add by
 * hand. Picking rows shows the selection bar: Fix values on them, or Merge
 * them (2 to 10) into one. A cell is one line: a long value ends in … and
 * reads whole in its tooltip. A record opens with the page's keys, so it can
 * step to the previous and next. The status bar says the type and its total.
 *
 * `/g/:graph/model/records` with no type opens the first one there is.
 */

import {
	Checkbox,
	type FieldConfig,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import { dataVar } from "@invana/styling/color";
import { type ColumnDef, DataTable } from "@invana/tables";
import {
	Badge,
	Button,
	EmptyState,
	FilterChip,
	linkVariants,
	Popover,
	PopoverContent,
	PopoverTrigger,
	SearchInput,
} from "@invana/ui";
import {
	ChevronLeft,
	ChevronRight,
	Filter,
	Merge,
	Pencil,
	Sparkles,
	Upload,
} from "lucide-react";
import { useState } from "react";
import { Link, Navigate, useParams, useSearchParams } from "react-router";
import { clock, when as whenAt } from "@/app/ago";
import { count, PageTitle } from "@/app/PageTitle";
import { usePageStatus } from "@/app/StatusBar";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { useHues } from "@/model/hues";
import { isNotFound } from "@/model/isNotFound";
import { modelPaths } from "@/model/paths";
import { useGraph, useModel } from "@/model/queries";
import { DeprecatedNote } from "@/model/standing";
import { AddDialog } from "./AddDialog";
import { FixDialog } from "./FixDialog";
import { counted, shown, when } from "./format";
import { MergeDialog } from "./MergeDialog";
import {
	type RecordPage as Page,
	type RecordQuery,
	useRecordCounts,
	useRecords,
} from "./queries";
import { UploadDialog } from "./UploadDialog";

type Row = Page["records"][number];
const MERGE_MAX = 10; // the survivor and the 9 records a merge folds into it

/**
 * The table's filters, in the URL so a link (or the assistant's Apply to
 * Records) opens it filtered: `?q=Dub&where=country:IE&by=assistant`. `by`
 * marks filters the assistant set; any edit makes them the person's.
 */
export function recordFilters(params: URLSearchParams) {
	return {
		q: params.get("q") ?? "",
		where: params.getAll("where"),
		byAssistant: params.get("by") === "assistant",
	};
}

/** The search part of a Records link with these filters. */
export function recordSearch(
	q: string,
	where: string[],
	by?: "assistant",
): string {
	const params = new URLSearchParams();
	if (q) params.set("q", q);
	for (const w of where) params.append("where", w);
	if (by) params.set("by", by);
	const text = params.toString();
	return text ? `?${text}` : "";
}

/** `/records`: the first node type there is, or a note that there is none. */
export function RecordsIndex() {
	const { graph = "" } = useParams();
	const counts = useRecordCounts(graph);
	const first = counts.data?.[0];
	if (first)
		return (
			<Navigate
				to={modelPaths.records(graph, first.model, first.type)}
				replace
			/>
		);
	return (
		<div className="flex flex-col gap-4 p-6">
			<PageTitle title="Records" />
			{counts.isPending ? (
				<Loading />
			) : counts.isError ? (
				<ErrorAlert
					error={counts.error}
					onRetry={() => void counts.refetch()}
				/>
			) : (
				<EmptyState
					title="No node types yet"
					description="Publish a model with a node type, and its records show here."
				/>
			)}
		</div>
	);
}

/** When the engine counted, as the count line says it: `at 10:02` today, else the day. */
const countedAt = (iso: string) =>
	whenAt(iso).startsWith("Today ") ? `at ${clock(iso)}` : whenAt(iso);

/** What a record page is handed by the list it was opened from, to step through it. */
export interface RecordListState {
	keys: string[];
}

export function RecordsPage() {
	const { graph = "", model = "", type = "" } = useParams();
	const hue = useHues(graph);
	const graphInfo = useGraph(graph).data;
	const modelQuery = useModel(graph, model);
	const info = modelQuery.data;
	const shape = info?.active_version?.node_types.find((t) => t.name === type);
	const [params, setParams] = useSearchParams();
	const { q, where, byAssistant } = recordFilters(params);
	// Settings and other keys stay; editing a filter makes them the person's.
	const setFilters = (next: { q?: string; where?: string[] }) => {
		const updated = new URLSearchParams(params);
		updated.delete("by");
		if (next.q !== undefined) {
			if (next.q) updated.set("q", next.q);
			else updated.delete("q");
		}
		if (next.where !== undefined) {
			updated.delete("where");
			for (const w of next.where) updated.append("where", w);
		}
		setParams(updated, { replace: true });
	};
	const setQ = (next: string) => setFilters({ q: next });
	const setWhere = (next: string[]) => setFilters({ where: next });
	const [page, setPage] = useState<Pick<RecordQuery, "after" | "before">>({});
	const form = useForm<FieldValues>({
		defaultValues: { filter: { property: "", value: "" } },
	});
	const adding = form.watch("filter") as { property: string; value: string };
	const [uploading, setUploading] = useState(false);
	const [addingRecords, setAddingRecords] = useState(false);
	const [filtering, setFiltering] = useState(false);
	const [picked, setPicked] = useState<string[]>([]);
	const [fixing, setFixing] = useState(false);
	const [merging, setMerging] = useState(false);
	const records = useRecords(graph, model, type, {
		q: q || undefined,
		where,
		...page,
	});
	const properties = shape?.properties ?? [];
	const filterFields: FieldConfig[] = [
		{
			name: "property",
			type: "select",
			label: "Filter by a property",
			placeholder: "Filter by a property",
			hideLabel: true,
			options: properties.map((p) => ({ label: p.name, value: p.name })),
		},
		...(adding.property
			? ([
					{
						name: "value",
						type: "text",
						label: `${adding.property} equals`,
						hideLabel: true,
						autoFocus: true,
					},
				] satisfies FieldConfig[])
			: []),
	];
	const key = properties.find((p) => p.key);
	// The properties the engine's search reads, as it names them.
	const searched = records.data?.searched ?? [];
	const findBy = `Find by ${searched.length ? searched.join(" or ") : (key?.name ?? "key")}`;
	const data = records.data;
	usePageStatus(data ? `${type} · ${counted(data.total, "record")}` : null);
	const listState: RecordListState = {
		keys: data?.records.map((r) => String(r.key)) ?? [],
	};
	const filtersText = where.map((w) => w.replace(":", " = ")).join(" · ");
	const restart = () => setPage({});
	const toggle = (k: string) =>
		setPicked(
			picked.includes(k) ? picked.filter((p) => p !== k) : [...picked, k],
		);
	const numeric = (range: string) => range === "int" || range === "float";
	const columns: ColumnDef<Row>[] = [
		{
			id: "pick",
			header: "",
			cell: ({ row }: { row: { original: Row } }) => (
				<Checkbox
					aria-label={`Pick ${String(row.original.key)}`}
					checked={picked.includes(String(row.original.key))}
					onCheckedChange={() => toggle(String(row.original.key))}
				/>
			),
		},
		...properties.map(
			(p): ColumnDef<Row> => ({
				id: p.name,
				header: () => (
					<span className="whitespace-nowrap">
						{p.name}
						{p.key ? " ↑" : ""}
					</span>
				),
				cell: ({ row }) => {
					const value = row.original.values[p.name];
					const none = value === undefined || value === null || value === "";
					const text = shown(value);
					return (
						<span
							title={none ? undefined : text}
							className={[
								"block max-w-60 truncate whitespace-nowrap",
								numeric(p.range) ? "text-right" : "",
								none ? "text-muted-foreground" : "",
							].join(" ")}
						>
							{p.key ? (
								<Link
									className="font-mono font-semibold text-foreground no-underline"
									to={modelPaths.record(
										graph,
										model,
										type,
										String(row.original.key),
									)}
									state={listState}
								>
									{text}
								</Link>
							) : (
								text
							)}
						</span>
					);
				},
			}),
		),
		{
			id: "source",
			header: "Source",
			cell: ({ row }) => {
				const source = row.original.source;
				return source ? (
					<Link
						className="whitespace-nowrap text-muted-foreground text-sm"
						to={modelPaths.load(graph, source.id)}
					>
						{source.source} · {when(source.at)}
					</Link>
				) : (
					<span className="text-muted-foreground">—</span>
				);
			},
		},
	];

	if (modelQuery.isPending) return <Loading />;
	if (modelQuery.isError)
		return isNotFound(modelQuery.error) ? (
			<NotFound
				thing="Model"
				backTo={modelPaths.records(graph)}
				backLabel="Records"
			/>
		) : (
			<div className="p-6">
				<ErrorAlert
					error={modelQuery.error}
					onRetry={() => void modelQuery.refetch()}
				/>
			</div>
		);
	if (!shape)
		return (
			<NotFound
				thing="Type"
				backTo={modelPaths.records(graph)}
				backLabel="Records"
			/>
		);

	return (
		<div className="flex h-full flex-col gap-3 overflow-auto p-6">
			<PageTitle
				title={
					<span className="flex items-center gap-2.5">
						<span
							aria-hidden
							className="size-3 shrink-0 rounded-full"
							style={{ background: dataVar(hue(model)) }}
						/>
						{type}
					</span>
				}
				badges={
					<Badge variant="outline" size="sm">
						{[
							`${model}${info?.active ? ` v${info.active}` : ""}`,
							graph,
							graphInfo?.connection_kind,
						]
							.filter(Boolean)
							.join(" · ")}
					</Badge>
				}
				inline
				lead={[
					shape.description,
					`key ${key?.name} · ${count(properties.length, "property", "properties")}`,
				]
					.filter(Boolean)
					.join(" · ")}
				actions={
					<>
						<Link
							className={`${linkVariants()} text-sm`}
							to={modelPaths.model(graph, model)}
						>
							The type in Model
						</Link>
						<Button
							size="sm"
							variant="outline"
							onClick={() => setUploading(true)}
						>
							<Upload /> Load into {type}
						</Button>
					</>
				}
			/>
			{shape.status === "deprecated" && <DeprecatedNote />}

			<div className="flex flex-wrap items-center gap-2">
				<div className="w-72">
					<SearchInput
						inputSize="sm"
						aria-label={findBy}
						placeholder={findBy}
						value={q}
						onChange={(next) => {
							setQ(next);
							restart();
						}}
						clearable
					/>
				</div>
				{byAssistant && (q || where.length > 0) && (
					<Badge variant="soft" tone="primary" className="gap-1">
						<Sparkles className="size-3" /> Filters from the assistant
					</Badge>
				)}
				{where.map((pair) => {
					const [property, ...rest] = pair.split(":");
					return (
						<FilterChip
							key={pair}
							label={property}
							value={`= ${rest.join(":")}`}
							active
							removeLabel={`Remove the filter ${pair.replace(":", " = ")}`}
							onRemove={() => {
								setWhere(where.filter((w) => w !== pair));
								restart();
							}}
						/>
					);
				})}
				<Popover open={filtering} onOpenChange={setFiltering}>
					<PopoverTrigger asChild>
						<Button size="sm" variant="ghost">
							<Filter /> Filter by a property
						</Button>
					</PopoverTrigger>
					<PopoverContent align="start" className="w-80">
						<Form {...form}>
							<form
								className="flex flex-col gap-2"
								onSubmit={form.handleSubmit(() => {
									if (!adding.property) return;
									setWhere([...where, `${adding.property}:${adding.value}`]);
									form.reset();
									setFiltering(false);
									restart();
								})}
							>
								<FormField.ObjectField
									control={form.control}
									name="filter"
									fields={filterFields}
									labelPosition="top"
									columns={1}
								/>
								{adding.property && (
									<Button size="sm" type="submit" className="self-end">
										Add
									</Button>
								)}
							</form>
						</Form>
					</PopoverContent>
				</Popover>
				<span className="grow" />
				{data && (
					<span className="text-muted-foreground text-sm">
						{data.records.length.toLocaleString()} of{" "}
						{counted(data.total, `${type} record`)} · in key order · counted by
						the engine {countedAt(data.counted_at)}
					</span>
				)}
			</div>

			{records.isError && (
				<ErrorAlert
					error={records.error}
					onRetry={() => void records.refetch()}
				/>
			)}
			{records.isPending && <Loading />}
			{data && data.records.length === 0 && (
				<EmptyState
					title={`No ${type} records${q || where.length ? " match" : " yet"}`}
					description={
						q || where.length
							? "Clear the search or a filter."
							: `Load a file or a dataset into ${type}, or type records by hand. Every write is checked against ${model}${info?.active ? ` v${info.active}` : ""} and can be undone.`
					}
					actions={
						q || where.length ? undefined : (
							<>
								<Button size="sm" onClick={() => setUploading(true)}>
									<Upload /> Upload a file
								</Button>
								<Button
									size="sm"
									variant="outline"
									onClick={() => setAddingRecords(true)}
								>
									<Pencil /> Add by hand
								</Button>
							</>
						)
					}
				/>
			)}
			{data && data.records.length > 0 && (
				<DataTable<Row>
					data={data.records}
					columns={columns}
					getRowId={(row) => String(row.key)}
					enableSorting={false}
					enableColumnVisibility={false}
					selection={{
						count: picked.length,
						actions: (
							<>
								<span className="truncate font-mono text-muted-foreground text-sm">
									{picked.join(" · ")}
								</span>
								<span className="grow" />
								<span className="text-muted-foreground text-sm">
									Fix and Merge are write tools: Modellers and Admins
								</span>
								<Button
									size="sm"
									variant="outline"
									onClick={() => setFixing(true)}
								>
									<Pencil /> Fix values
								</Button>
								<Button
									size="sm"
									variant="outline"
									disabled={picked.length < 2 || picked.length > MERGE_MAX}
									title={
										picked.length < 2
											? "Pick two records or more to merge"
											: undefined
									}
									onClick={() => setMerging(true)}
								>
									<Merge /> Merge
								</Button>
							</>
						),
						onClear: () => setPicked([]),
					}}
				/>
			)}
			{data && data.records.length > 0 && (
				<div className="flex items-center justify-end gap-2">
					<span className="text-muted-foreground text-sm">
						{/* Keyset pages: only the first, with no previous, knows where it starts. */}
						{data.previous === null || data.previous === undefined
							? `1–${data.records.length.toLocaleString()}`
							: data.records.length.toLocaleString()}{" "}
						of {data.total.toLocaleString()}
						{filtersText ? ` · ${filtersText}` : ""}
					</span>
					<span className="grow" />
					<Button
						size="sm"
						variant="outline"
						disabled={data.previous === null || data.previous === undefined}
						onClick={() => setPage({ before: String(data.previous) })}
					>
						<ChevronLeft /> Previous
					</Button>
					<Button
						size="sm"
						variant="outline"
						disabled={data.next === null || data.next === undefined}
						onClick={() => setPage({ after: String(data.next) })}
					>
						Next <ChevronRight />
					</Button>
				</div>
			)}
			{fixing && (
				<FixDialog
					graph={graph}
					model={model}
					type={type}
					keys={picked}
					onClose={() => setFixing(false)}
					onDone={() => setPicked([])}
				/>
			)}
			{merging && (
				<MergeDialog
					graph={graph}
					model={model}
					type={type}
					keys={picked}
					onClose={() => {
						setMerging(false);
						setPicked([]);
					}}
				/>
			)}
			{addingRecords && (
				<AddDialog
					graph={graph}
					into={{ model, type }}
					onClose={() => setAddingRecords(false)}
				/>
			)}
			{uploading && (
				<UploadDialog
					graph={graph}
					into={{ model, type }}
					onClose={() => setUploading(false)}
				/>
			)}
		</div>
	);
}
