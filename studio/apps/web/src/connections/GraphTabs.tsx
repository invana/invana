/**
 * A graph connection's own tabs, for admins, as its connector's capabilities
 * allow: Schema (node labels and relationship types with counts and property
 * keys), Sample (nodes of a label picked from the schema) and Indexes (indexes
 * and uniqueness constraints). Each is a diagnostic outside any World; everyone
 * reads a graph's data through a World.
 */

import {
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
import { useIndexes, useSample, useSchema } from "./queries";

const count = new Intl.NumberFormat();

type LabelInfo = { name: string; count: number; properties: string[] };

function Labels({
	title,
	description,
	rows,
	selected,
	onSelect,
}: {
	title: string;
	description: string;
	rows: LabelInfo[];
	selected?: string | null;
	onSelect?: (name: string) => void;
}) {
	return (
		<Card>
			<CardHeader>
				<CardTitle>{title}</CardTitle>
				<CardDescription>{description}</CardDescription>
			</CardHeader>
			<CardContent>
				{rows.length === 0 ? (
					<p className="text-muted-foreground">None.</p>
				) : (
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Name</TableHead>
								<TableHead className="text-right">Count</TableHead>
								<TableHead>Properties</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{rows.map((row) => (
								<TableRow
									key={row.name}
									data-state={selected === row.name ? "selected" : undefined}
									className={onSelect ? "cursor-pointer" : undefined}
									onClick={() => onSelect?.(row.name)}
								>
									<TableCell className="font-medium">{row.name}</TableCell>
									<TableCell className="text-right tabular-nums">
										{count.format(row.count)}
									</TableCell>
									<TableCell className="text-muted-foreground">
										{row.properties.join(", ") || "—"}
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				)}
			</CardContent>
		</Card>
	);
}

function Sample({ id, label }: { id: string; label: string }) {
	const nodes = useSample(id, label);
	if (nodes.isPending) return <Spinner />;
	if (nodes.isError) {
		return <p className="text-destructive">{problemMessage(nodes.error)}</p>;
	}
	const keys = [
		...new Set(nodes.data.flatMap((n) => Object.keys(n.properties))),
	]
		.sort()
		.slice(0, 8);
	return (
		<Card>
			<CardHeader>
				<CardTitle>Sample of {label}</CardTitle>
				<CardDescription>Up to 50 nodes.</CardDescription>
			</CardHeader>
			<CardContent className="overflow-x-auto">
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>id</TableHead>
							{keys.map((k) => (
								<TableHead key={k}>{k}</TableHead>
							))}
						</TableRow>
					</TableHeader>
					<TableBody>
						{nodes.data.map((node) => (
							<TableRow key={node.id}>
								<TableCell className="font-mono text-muted-foreground">
									{node.id}
								</TableCell>
								{keys.map((k) => (
									<TableCell key={k}>
										{node.properties[k] === undefined
											? "—"
											: String(
													typeof node.properties[k] === "object"
														? JSON.stringify(node.properties[k])
														: node.properties[k],
												)}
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

export function SchemaTab({ id }: { id: string }) {
	const schema = useSchema(id);
	if (!schema.data) return <Loading error={schema.error} />;
	return (
		<div className="grid gap-6">
			<Labels
				title="Node labels"
				description="What the graph holds."
				rows={schema.data.node_labels}
			/>
			<Labels
				title="Relationship types"
				description="How the nodes connect."
				rows={schema.data.relationship_types}
			/>
		</div>
	);
}

export function SampleTab({ id }: { id: string }) {
	const schema = useSchema(id);
	const [label, setLabel] = useState<string | null>(null);
	if (!schema.data) return <Loading error={schema.error} />;
	return (
		<div className="grid gap-6">
			<Labels
				title="Node labels"
				description="Choose one to see a sample."
				rows={schema.data.node_labels}
				selected={label}
				onSelect={setLabel}
			/>
			{label && <Sample id={id} label={label} />}
		</div>
	);
}

export function IndexesTab({ id }: { id: string }) {
	const indexes = useIndexes(id);
	if (!indexes.data) return <Loading error={indexes.error} />;
	return (
		<Card>
			<CardHeader>
				<CardTitle>Indexes and constraints</CardTitle>
				<CardDescription>
					On node labels; a published model declares the ones it needs.
				</CardDescription>
			</CardHeader>
			<CardContent>
				{indexes.data.length === 0 ? (
					<p className="text-muted-foreground">None.</p>
				) : (
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Label</TableHead>
								<TableHead>Keys</TableHead>
								<TableHead>Kind</TableHead>
								<TableHead>Name</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{indexes.data.map((i) => (
								<TableRow key={`${i.label}:${i.keys.join(",")}:${i.kind}`}>
									<TableCell className="font-medium">{i.label}</TableCell>
									<TableCell>{i.keys.join(", ")}</TableCell>
									<TableCell>{i.kind}</TableCell>
									<TableCell className="font-mono text-muted-foreground">
										{i.name ?? "—"}
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				)}
			</CardContent>
		</Card>
	);
}
