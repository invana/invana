/**
 * One record, as the canvas board "One record" draws it, read inside the
 * default World: its key and name, its type, model, key and Graph; *n of N*
 * with Previous and Next when it was opened from a list of records; underline
 * tabs counted by the engine (Values · Edges · History). Values lists each
 * value with its range and the load or fix that last wrote it; beside it, or
 * under it when the main content is short of room, its latest history and its
 * edges counted per type and direction. Fix values opens its form; once the
 * fix settles, the values and history read again.
 */
import { dataVar } from "@invana/styling/color";
import {
	Badge,
	Button,
	Card,
	linkVariants,
	RecordPager,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
	Tabs,
	TabsContent,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import { Pencil } from "lucide-react";
import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { useHues } from "@/model/hues";
import { isNotFound } from "@/model/isNotFound";
import { modelPaths } from "@/model/paths";
import { useGraph, useModel } from "@/model/queries";
import { FixDialog } from "./FixDialog";
import { shown, when } from "./format";
import {
	type RecordEvent,
	type RecordInfo,
	useRecord,
	useRecordHistory,
} from "./queries";
import type { RecordListState } from "./RecordsPage";
import { nameProperty } from "./words";

const KIND_TONE: Record<
	RecordEvent["kind"],
	"success" | "info" | "muted" | "warning"
> = {
	created: "success",
	updated: "info",
	restored: "warning",
	removed: "muted",
};

/** How many of the latest writes the column beside Values shows. */
const LATEST = 3;

/** An edge row's words, short inside the record's own model: `route · out to airport`. */
const edgeLabel = (e: RecordInfo["edges"][number], model: string) => {
	const own = (name: string) =>
		name.startsWith(`${model}.`) ? name.slice(model.length + 1) : name;
	return `${own(e.type)} · ${e.direction === "out" ? "out to" : "in from"} ${own(e.other)}`;
};

/** What last wrote a value, as Written by says it: `Load · airports-2026.csv`, `Fix · priya`. */
function writtenBy(w: RecordEvent["load"]): string {
	if (w.how === "upload" || w.how === "connection") return `Load · ${w.source}`;
	const how = w.how.charAt(0).toUpperCase() + w.how.slice(1);
	return `${how} · ${w.by_name ?? w.by ?? w.source}`;
}

/** A write to the record: what wrote it, who and when, and what it changed. */
function HistoryEntry({ graph, e }: { graph: string; e: RecordEvent }) {
	return (
		<div className="flex gap-2.5">
			<StatusDot tone={KIND_TONE[e.kind]} size="xs" className="mt-1.5" />
			<div className="flex min-w-0 grow flex-col gap-0.5">
				<span>
					<Link
						className={`${linkVariants()} font-semibold`}
						to={modelPaths.load(graph, e.load.id)}
					>
						{e.load.source}
					</Link>{" "}
					<span className="text-muted-foreground text-sm">
						· {e.load.by_name ?? e.load.by ?? "someone"} · {when(e.load.at)}
					</span>
				</span>
				<span className="text-muted-foreground text-sm">
					{e.changes
						.map((c) => `${c.property} ${shown(c.before)} → ${shown(c.after)}`)
						.join(" · ")}
				</span>
			</div>
		</div>
	);
}

export function RecordPage() {
	const { graph = "", model = "", type = "", key = "" } = useParams();
	const list = (useLocation().state as RecordListState | null)?.keys;
	const navigate = useNavigate();
	const hue = useHues(graph);
	const graphInfo = useGraph(graph).data;
	const record = useRecord(graph, model, type, key);
	const history = useRecordHistory(graph, model, type, key);
	const [fixing, setFixing] = useState(false);
	const info = useModel(graph, model).data;
	const shape = info?.active_version?.node_types.find((t) => t.name === type);
	const keyProperty = shape?.properties.find((p) => p.key);
	const namer = nameProperty(shape?.properties ?? []);
	const data = record.data;
	const name = data?.values.find((v) => v.property === namer?.name)?.value;
	const at = list?.indexOf(key) ?? -1;
	const step = (to: string | undefined) =>
		to ? modelPaths.record(graph, model, type, to) : undefined;
	const previous = at > 0 ? step(list?.[at - 1]) : undefined;
	const next = at >= 0 ? step(list?.[at + 1]) : undefined;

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
						<span>
							{key}
							{name !== undefined && name !== null && name !== ""
								? ` · ${shown(name)}`
								: ""}
						</span>
					</span>
				}
				badges={
					<Badge variant="outline" size="sm">
						{type} · {model}
						{info?.active ? ` v${info.active}` : ""}
					</Badge>
				}
				inline
				lead={[
					keyProperty ? `key ${keyProperty.name} = ${key}` : null,
					graph,
					graphInfo?.connector_title ?? graphInfo?.connection_kind,
				]
					.filter(Boolean)
					.join(" · ")}
				actions={
					<>
						{list && at >= 0 && (
							<RecordPager
								position={`${at + 1} of ${list.length.toLocaleString()}`}
								previousLabel={`Previous ${type} record`}
								nextLabel={`Next ${type} record`}
								onPrevious={
									previous
										? () => navigate(previous, { state: { keys: list } })
										: undefined
								}
								onNext={
									next
										? () => navigate(next, { state: { keys: list } })
										: undefined
								}
							/>
						)}
						{data && (
							<Button size="sm" onClick={() => setFixing(true)}>
								<Pencil /> Fix values
							</Button>
						)}
					</>
				}
			/>
			{fixing && (
				<FixDialog
					graph={graph}
					model={model}
					type={type}
					keys={[key]}
					onClose={() => setFixing(false)}
				/>
			)}

			{record.isPending && <Loading />}
			{record.isError &&
				(isNotFound(record.error) ? (
					<NotFound
						thing="Record"
						backTo={modelPaths.records(graph, model, type)}
						backLabel={`All ${type} records`}
					/>
				) : (
					<ErrorAlert
						error={record.error}
						onRetry={() => void record.refetch()}
					/>
				))}
			{data && (
				<Tabs variant="underline" defaultValue="values">
					<div className="relative">
						<TabsList>
							<TabsTrigger value="values">
								Values · {data.counts.values.toLocaleString()}
							</TabsTrigger>
							<TabsTrigger value="edges">
								Edges · {data.counts.edges.toLocaleString()}
							</TabsTrigger>
							<TabsTrigger value="history">
								History · {data.counts.history.toLocaleString()}
							</TabsTrigger>
						</TabsList>
						<span className="absolute inset-y-0 right-0 flex items-center text-muted-foreground text-sm">
							Read inside the World Default · values as stored
						</span>
					</div>
					<TabsContent
						value="values"
						className="grid gap-6 @wide/main:grid-cols-[minmax(0,1fr)_340px]"
					>
						<div className="flex min-w-0 flex-col gap-2">
							<Table>
								<TableHeader>
									<TableRow>
										<TableHead>Property</TableHead>
										<TableHead>Value</TableHead>
										<TableHead>Range</TableHead>
										<TableHead>Written by</TableHead>
										<TableHead>When</TableHead>
									</TableRow>
								</TableHeader>
								<TableBody>
									{data.values.map((v) => (
										<TableRow key={v.property}>
											<TableCell className="font-semibold">
												<span className="flex items-center gap-2">
													{v.property}
													{v.property === keyProperty?.name && (
														<Badge variant="outline" size="xs">
															key
														</Badge>
													)}
												</span>
											</TableCell>
											<TableCell
												className={`font-mono ${v.value === null || v.value === undefined || v.value === "" ? "text-muted-foreground" : ""}`}
											>
												{shown(v.value)}
											</TableCell>
											<TableCell className="text-muted-foreground">
												{v.range}
											</TableCell>
											<TableCell className="text-sm">
												{v.written_by ? (
													<Link
														className={linkVariants()}
														to={modelPaths.load(graph, v.written_by.id)}
													>
														{writtenBy(v.written_by)}
													</Link>
												) : (
													<span className="text-muted-foreground">
														Not by a load
													</span>
												)}
											</TableCell>
											<TableCell className="whitespace-nowrap text-muted-foreground text-sm">
												{when(v.written_by?.at)}
											</TableCell>
										</TableRow>
									))}
								</TableBody>
							</Table>
							<p className="text-muted-foreground text-sm">
								Every value keeps the load or fix that last wrote it. A property
								the model does not declare is never shown.
							</p>
						</div>
						<aside className="flex min-w-0 flex-col gap-5">
							<Card className="flex flex-col gap-2.5 p-4">
								<h2 className="font-semibold text-muted-foreground text-xs uppercase tracking-wide">
									History
								</h2>
								{history.data?.length === 0 && (
									<p className="text-muted-foreground text-sm">
										No load wrote this record.
									</p>
								)}
								{history.data?.slice(0, LATEST).map((e) => (
									<HistoryEntry key={e.id} graph={graph} e={e} />
								))}
							</Card>
							<Card className="flex flex-col gap-1.5 p-4">
								<h2 className="font-semibold text-muted-foreground text-xs uppercase tracking-wide">
									Edges · counted by the engine
								</h2>
								{data.edges.length === 0 ? (
									<p className="text-muted-foreground text-sm">
										No edges in this World.
									</p>
								) : (
									data.edges.map((e) => (
										<span
											key={`${e.type}:${e.direction}:${e.other}`}
											className="flex items-center gap-2 text-sm"
										>
											<span className="grow">{edgeLabel(e, model)}</span>
											<span className="text-muted-foreground">
												{e.count.toLocaleString()}
											</span>
										</span>
									))
								)}
							</Card>
						</aside>
					</TabsContent>
					<TabsContent value="edges">
						{data.edges.length === 0 ? (
							<p className="text-muted-foreground">No edges in this World.</p>
						) : (
							<ul className="flex max-w-xl flex-col gap-1.5">
								{data.edges.map((e) => (
									<li
										key={`${e.type}:${e.direction}:${e.other}`}
										className="flex items-center gap-2"
									>
										<span className="grow">{edgeLabel(e, model)}</span>
										<span className="text-muted-foreground text-sm">
											{e.count.toLocaleString()}
										</span>
									</li>
								))}
							</ul>
						)}
					</TabsContent>
					<TabsContent
						value="history"
						className="flex max-w-3xl flex-col gap-3"
					>
						{history.isError && (
							<ErrorAlert
								error={history.error}
								onRetry={() => void history.refetch()}
							/>
						)}
						{history.data?.length === 0 && (
							<p className="text-muted-foreground">
								No load wrote this record.
							</p>
						)}
						{history.data?.map((e) => (
							<HistoryEntry key={e.id} graph={graph} e={e} />
						))}
					</TabsContent>
				</Tabs>
			)}
		</div>
	);
}
