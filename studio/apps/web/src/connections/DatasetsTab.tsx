/**
 * A dataset source's Datasets tab (Files for a store of files): everything it holds, each with its kind,
 * count and fields; picking one shows its first rows. Counts are the source's
 * own estimates; what loaded a dataset comes with Loads.
 */

import {
	Badge,
	Card,
	CardContent,
	CardDescription,
	CardHeader,
	CardTitle,
	Spinner,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useState } from "react";
import { useDatasets, useRows } from "./queries";

const count = new Intl.NumberFormat();

function Loading({ error }: { error?: unknown }) {
	return error ? (
		<p role="alert" className="text-destructive">
			{problemMessage(error)}
		</p>
	) : (
		<div className="flex justify-center p-10">
			<Spinner />
		</div>
	);
}

export function DatasetsTab({ id, label }: { id: string; label: string }) {
	const datasets = useDatasets(id);
	const [picked, setPicked] = useState<string | null>(null);
	if (!datasets.data) return <Loading error={datasets.error} />;
	return (
		<div className="grid gap-6">
			<Card>
				<CardHeader>
					<CardTitle>{label}</CardTitle>
					<CardDescription>Choose one to see its first rows.</CardDescription>
				</CardHeader>
				<CardContent>
					{datasets.data.length === 0 ? (
						<p className="text-muted-foreground">None.</p>
					) : (
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>Name</TableHead>
									<TableHead>Kind</TableHead>
									<TableHead className="text-right">Count</TableHead>
									<TableHead>Fields</TableHead>
								</TableRow>
							</TableHeader>
							<TableBody>
								{datasets.data.map((d) => (
									<TableRow
										key={d.name}
										data-state={picked === d.name ? "selected" : undefined}
										className="cursor-pointer"
										onClick={() => setPicked(d.name)}
									>
										<TableCell className="font-medium">{d.name}</TableCell>
										<TableCell>
											<Badge variant="outline">{d.kind}</Badge>
										</TableCell>
										<TableCell className="text-right tabular-nums">
											{d.count == null ? "—" : count.format(d.count)}
										</TableCell>
										<TableCell className="text-muted-foreground">
											{d.fields.map((f) => `${f.name} ${f.type}`).join(", ") ||
												"—"}
										</TableCell>
									</TableRow>
								))}
							</TableBody>
						</Table>
					)}
				</CardContent>
			</Card>
			{picked && <Rows id={id} dataset={picked} />}
		</div>
	);
}

function Rows({ id, dataset }: { id: string; dataset: string }) {
	const rows = useRows(id, dataset);
	if (!rows.data) return <Loading error={rows.error} />;
	const keys = [...new Set(rows.data.rows.flatMap((r) => Object.keys(r)))];
	return (
		<Card>
			<CardHeader>
				<CardTitle>Rows of {dataset}</CardTitle>
				<CardDescription>Up to 50.</CardDescription>
			</CardHeader>
			<CardContent className="overflow-x-auto">
				<Table>
					<TableHeader>
						<TableRow>
							{keys.map((k) => (
								<TableHead key={k}>{k}</TableHead>
							))}
						</TableRow>
					</TableHeader>
					<TableBody>
						{rows.data.rows.map((row, i) => (
							// Rows have no key of their own; their order is the source's.
							// biome-ignore lint/suspicious/noArrayIndexKey: see above
							<TableRow key={i}>
								{keys.map((k) => (
									<TableCell key={k}>
										{row[k] == null
											? "—"
											: typeof row[k] === "object"
												? JSON.stringify(row[k])
												: String(row[k])}
									</TableCell>
								))}
							</TableRow>
						))}
					</TableBody>
				</Table>
			</CardContent>
		</Card>
	);
}
