/**
 * A node type's records, in key order, as the engine reads them inside the
 * default World: a column per property the type declares and the Source (the
 * load that last stamped it); search by the key or the first text property; a
 * `property = value` filter; previous and next by key. The total is the
 * engine's, with when it counted. Load into this type opens Upload.
 *
 * `/g/:graph/model/records` with no type opens the first one there is.
 */
import { Input } from "@invana/forms";
import {
	Badge,
	Button,
	EmptyState,
	RichSelect,
	SearchInput,
	Spinner,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useRole } from "@invana-studio/auth";
import { ChevronLeft, ChevronRight, Upload, X } from "lucide-react";
import { useState } from "react";
import { Link, Navigate, useParams } from "react-router";
import { hueOf } from "@/model/board";
import { modelPaths } from "@/model/paths";
import { useModel } from "@/model/queries";
import { shown, when } from "./format";
import { type RecordQuery, useRecordCounts, useRecords } from "./queries";
import { UploadDialog } from "./UploadDialog";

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
		<div className="p-6">
			{counts.isPending ? (
				<Spinner />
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
	const info = useModel(graph, model).data;
	const shape = info?.active_version?.node_types.find((t) => t.name === type);
	const [q, setQ] = useState("");
	const [where, setWhere] = useState<string[]>([]);
	const [page, setPage] = useState<Pick<RecordQuery, "after" | "before">>({});
	const [adding, setAdding] = useState<{ property: string; value: string }>({
		property: "",
		value: "",
	});
	const [uploading, setUploading] = useState(false);
	const records = useRecords(graph, model, type, {
		q: q || undefined,
		where,
		...page,
	});
	const properties = shape?.properties ?? [];
	const key = properties.find((p) => p.key);
	const data = records.data;
	const restart = () => setPage({});

	return (
		<div className="flex h-full flex-col gap-3 overflow-auto p-6">
			<div className="flex flex-wrap items-center gap-2.5">
				<span
					aria-hidden
					className="size-3 rounded-full"
					style={{ background: `var(--color-data-${hueOf(model)})` }}
				/>
				<h1 className="font-semibold text-xl">{type}</h1>
				<Badge variant="outline">
					{model}
					{info?.active ? ` v${info.active}` : ""}
				</Badge>
				{shape && (
					<span className="text-muted-foreground text-sm">
						{shape.description ? `${shape.description} · ` : ""}key {key?.name}{" "}
						· {properties.length} properties
					</span>
				)}
				<span className="grow" />
				<Link className="text-sm" to={modelPaths.model(graph, model)}>
					The type in Model
				</Link>
				{canModel && (
					<Button
						size="sm"
						variant="outline"
						onClick={() => setUploading(true)}
					>
						<Upload /> Load into {type}
					</Button>
				)}
			</div>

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
						{data.records.length.toLocaleString()} of{" "}
						{data.total.toLocaleString()} {type} records · in key order ·
						counted by the engine at {when(data.counted_at)}
					</span>
				)}
			</div>

			{records.isError && (
				<p role="alert" className="text-destructive">
					{problemMessage(records.error)}
				</p>
			)}
			{records.isPending && <Spinner />}
			{data && data.records.length === 0 && (
				<EmptyState
					title={`No ${type} records${q || where.length ? " match" : " yet"}`}
					description={
						q || where.length
							? "Clear the search or a filter."
							: `Load a file into ${type} and they show here.`
					}
				/>
			)}
			{data && data.records.length > 0 && (
				<div className="overflow-x-auto border">
					<Table>
						<TableHeader>
							<TableRow>
								{properties.map((p) => (
									<TableHead
										key={p.name}
										className={
											p.range === "int" || p.range === "float"
												? "text-right"
												: ""
										}
									>
										{p.name}
										{p.key ? " ↑" : ""}
									</TableHead>
								))}
								<TableHead>Source</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{data.records.map((r) => (
								<TableRow key={String(r.key)}>
									{properties.map((p) => {
										const value = r.values[p.name];
										const none = value === undefined || value === null;
										return (
											<TableCell
												key={p.name}
												className={[
													p.range === "int" || p.range === "float"
														? "text-right"
														: "",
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
															String(r.key),
														)}
													>
														{shown(value)}
													</Link>
												) : (
													shown(value)
												)}
											</TableCell>
										);
									})}
									<TableCell className="text-muted-foreground text-sm">
										{r.source ? (
											<Link to={modelPaths.load(graph, r.source.id)}>
												{r.source.source} · {when(r.source.at)}
											</Link>
										) : (
											"—"
										)}
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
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
