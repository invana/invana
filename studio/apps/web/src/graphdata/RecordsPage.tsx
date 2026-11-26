/**
 * A node type's records, in key order, as the engine reads them inside the
 * default World: a column per property the type declares and the Source (the
 * load that last stamped it); search by the key or the first text property; a
 * `property = value` filter; previous and next by key. The total is the
 * engine's, with when it counted. Load into this type opens Upload; Add by hand
 * opens its forms. Picking rows shows the selection bar: Fix values on them, or
 * Merge them (2 to 10) into one.
 *
 * `/g/:graph/model/records` with no type opens the first one there is.
 */

import { Checkbox, Input } from "@invana/forms";
import { dataVar } from "@invana/styling/color";
import { type ColumnDef, DataTable } from "@invana/tables";
import { Badge, Button, EmptyState, RichSelect, SearchInput } from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import {
	ChevronLeft,
	ChevronRight,
	Merge,
	Pencil,
	Sparkles,
	Upload,
	X,
} from "lucide-react";
import { useState } from "react";
import { Link, Navigate, useParams, useSearchParams } from "react-router";
import { count, PageTitle } from "@/app/PageTitle";
import { askA, ErrorAlert, Loading, NotFound } from "@/app/states";
import { hueOf } from "@/model/board";
import { isNotFound } from "@/model/isNotFound";
import { modelPaths } from "@/model/paths";
import { useModel } from "@/model/queries";
import { AddDialog } from "./AddDialog";
import { FixDialog } from "./FixDialog";
import { shown, when } from "./format";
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

export function RecordsPage() {
	const { graph = "", model = "", type = "" } = useParams();
	const { canModel } = useRole();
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
	const [adding, setAdding] = useState<{ property: string; value: string }>({
		property: "",
		value: "",
	});
	const [uploading, setUploading] = useState(false);
	const [addingRecords, setAddingRecords] = useState(false);
	const [picked, setPicked] = useState<string[]>([]);
	const [fixing, setFixing] = useState(false);
	const [merging, setMerging] = useState(false);
	const records = useRecords(graph, model, type, {
		q: q || undefined,
		where,
		...page,
	});
	const properties = shape?.properties ?? [];
	const key = properties.find((p) => p.key);
	const data = records.data;
	const restart = () => setPage({});
	const toggle = (k: string) =>
		setPicked(
			picked.includes(k) ? picked.filter((p) => p !== k) : [...picked, k],
		);
	const numeric = (range: string) => range === "int" || range === "float";
	const columns: ColumnDef<Row>[] = [
		...(canModel
			? [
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
				]
			: []),
		...properties.map(
			(p): ColumnDef<Row> => ({
				id: p.name,
				header: `${p.name}${p.key ? " ↑" : ""}`,
				cell: ({ row }) => {
					const value = row.original.values[p.name];
					const none = value === undefined || value === null;
					const text = shown(value);
					return (
						<span
							className={[
								numeric(p.range) ? "block text-right" : "",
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
						className="text-muted-foreground text-sm"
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
	const mayLoad = canModel;
	const askModeller = (to: string) =>
		mayLoad ? undefined : String(askA("modeller", to));

	return (
		<div className="flex h-full flex-col gap-3 overflow-auto p-6">
			<PageTitle
				title={
					<span className="flex items-center gap-2.5">
						<span
							aria-hidden
							className="size-3 shrink-0 rounded-full"
							style={{ background: dataVar(hueOf(model)) }}
						/>
						{type}
					</span>
				}
				lead={[
					`${model}${info?.active ? ` v${info.active}` : ""}`,
					shape.description,
					`key ${key?.name} · ${count(properties.length, "property", "properties")}`,
					data
						? `${data.total.toLocaleString()} ${type} records in the default World, counted by the engine at ${when(data.counted_at)}`
						: null,
				]
					.filter(Boolean)
					.join(" · ")}
				actions={
					<>
						<Link className="text-sm" to={modelPaths.model(graph, model)}>
							The type in Model
						</Link>
						<Button
							size="sm"
							variant="outline"
							disabled={!mayLoad}
							title={askModeller("add records")}
							onClick={() => setAddingRecords(true)}
						>
							<Pencil /> Add by hand
						</Button>
						<Button
							size="sm"
							variant="outline"
							disabled={!mayLoad}
							title={askModeller("load a file")}
							onClick={() => setUploading(true)}
						>
							<Upload /> Load into {type}
						</Button>
					</>
				}
			/>

			<div className="flex flex-wrap items-center gap-2">
				<div className="w-72">
					<SearchInput
						inputSize="sm"
						aria-label={`Find by ${key?.name ?? "key"}`}
						placeholder={`Find by ${key?.name ?? "key"}`}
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
				{where.map((pair) => (
					<Badge key={pair} variant="outline" className="gap-1">
						{pair.replace(":", " = ")}
						<button
							type="button"
							aria-label={`Remove the filter ${pair.replace(":", " = ")}`}
							onClick={() => {
								setWhere(where.filter((w) => w !== pair));
								restart();
							}}
						>
							<X className="size-3" />
						</button>
					</Badge>
				))}
				<form
					className="flex items-center gap-1"
					onSubmit={(event) => {
						event.preventDefault();
						if (!adding.property) return;
						setWhere([...where, `${adding.property}:${adding.value}`]);
						setAdding({ property: "", value: "" });
						restart();
					}}
				>
					<RichSelect
						label="Property"
						triggerAriaLabel="Filter by a property"
						placeholder="Filter by a property"
						value={adding.property}
						options={properties.map((p) => ({ value: p.name, label: p.name }))}
						onChange={(v) => setAdding({ ...adding, property: v as string })}
					/>
					{adding.property && (
						<>
							<Input
								aria-label={`${adding.property} equals`}
								className="h-8 w-40"
								value={adding.value}
								onChange={(e) =>
									setAdding({ ...adding, value: e.target.value })
								}
								autoFocus
							/>
							<Button size="sm" type="submit" variant="ghost">
								Add
							</Button>
						</>
					)}
				</form>
				<span className="grow" />
				{data && (
					<span className="text-muted-foreground text-sm">
						{data.records.length.toLocaleString()} shown · in key order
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
							: canModel
								? `Load a file into ${type} and they show here.`
								: askA("modeller", `load a file into ${type}`)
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
			{data && (
				<div className="flex items-center justify-end gap-2">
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
