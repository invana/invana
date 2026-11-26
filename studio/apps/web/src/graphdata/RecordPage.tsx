/**
 * One record, read inside the default World: its values, each with its range
 * and the load that last wrote it; its edges, counted by the engine per type
 * and direction; and its history, load by load. Guardrails apply: a masked
 * value reads as •••, one that never leaves is not shown. Fix values opens
 * its form; once the fix settles, the values and history read again.
 */
import { dataVar } from "@invana/styling/color";
import {
	Button,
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
import { useRole } from "@invana-studio/auth";
import { Pencil } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { PageTitle } from "@/app/PageTitle";
import { askA, ErrorAlert, Loading, NotFound } from "@/app/states";
import { hueOf } from "@/model/board";
import { isNotFound } from "@/model/isNotFound";
import { modelPaths } from "@/model/paths";
import { useModel } from "@/model/queries";
import { FixDialog } from "./FixDialog";
import { shown, when } from "./format";
import { type RecordEvent, useRecord, useRecordHistory } from "./queries";

const KIND_TONE: Record<
	RecordEvent["kind"],
	"success" | "info" | "muted" | "warning"
> = {
	created: "success",
	updated: "info",
	restored: "warning",
	removed: "muted",
};

export function RecordPage() {
	const { graph = "", model = "", type = "", key = "" } = useParams();
	const record = useRecord(graph, model, type, key);
	const history = useRecordHistory(graph, model, type, key);
	const { canModel } = useRole();
	const [fixing, setFixing] = useState(false);
	const info = useModel(graph, model).data;
	const data = record.data;
	const name = data?.values.find((v) => v.property === "name")?.value;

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
						<span>
							<span className="font-mono">{key}</span>
							{typeof name === "string" ? ` · ${name}` : ""}
						</span>
					</span>
				}
				lead={`${type} · ${model}${info?.active ? ` v${info.active}` : ""}`}
				actions={
					<>
						<Link
							className="text-sm"
							to={modelPaths.records(graph, model, type)}
						>
							All {type} records
						</Link>
						{data && (
							<Button
								size="sm"
								disabled={!canModel}
								title={
									canModel ? undefined : String(askA("modeller", "fix values"))
								}
								onClick={() => setFixing(true)}
							>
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
				<Tabs defaultValue="values">
					<TabsList>
						<TabsTrigger value="values">Values</TabsTrigger>
						<TabsTrigger value="edges">Edges</TabsTrigger>
						<TabsTrigger value="history">History</TabsTrigger>
					</TabsList>
					<TabsContent value="values" className="flex flex-col gap-2">
						<div className="border">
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
												{v.property}
											</TableCell>
											<TableCell className="font-mono">
												{shown(v.value)}
											</TableCell>
											<TableCell className="text-muted-foreground">
												{v.range}
											</TableCell>
											<TableCell className="text-sm">
												{v.written_by ? (
													<Link to={modelPaths.load(graph, v.written_by.id)}>
														{v.written_by.source}
														{v.written_by.by ? ` · ${v.written_by.by}` : ""}
													</Link>
												) : (
													<span className="text-muted-foreground">
														Not by a load
													</span>
												)}
											</TableCell>
											<TableCell className="text-muted-foreground text-sm">
												{when(v.written_by?.at)}
											</TableCell>
										</TableRow>
									))}
								</TableBody>
							</Table>
						</div>
						<p className="text-muted-foreground text-sm">
							Every value keeps the load that last wrote it. A property the
							model does not declare is never shown.
							{data.provenance?.load_id
								? ` Last stamped by row ${data.provenance.row ?? "—"} of ${data.provenance.source ?? "a load"}.`
								: ""}
						</p>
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
										<span className="grow">
											{e.type} · {e.direction === "out" ? "out to" : "in from"}{" "}
											{e.other}
										</span>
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
							<div key={e.id} className="flex gap-2.5">
								<StatusDot
									tone={KIND_TONE[e.kind]}
									size="xs"
									className="mt-1.5"
								/>
								<div className="flex grow flex-col gap-0.5">
									<span>
										<Link
											className="font-semibold"
											to={modelPaths.load(graph, e.load.id)}
										>
											{e.load.source}
										</Link>{" "}
										<span className="text-muted-foreground text-sm">
											· {e.kind} · {e.load.by ?? "someone"} · {when(e.load.at)}
										</span>
									</span>
									<span className="text-muted-foreground text-sm">
										{e.changes
											.map(
												(c) =>
													`${c.property} ${shown(c.before)} → ${shown(c.after)}`,
											)
											.join(" · ")}
									</span>
								</div>
							</div>
						))}
					</TabsContent>
				</Tabs>
			)}
		</div>
	);
}
