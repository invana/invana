/**
 * One connection: what its graph holds, by label, and sample nodes of the
 * label chosen. Drawing the graph comes with Explore.
 */

import {
	Badge,
	Button,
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
import { useParams } from "react-router";
import { useConnections, useSample, useSchema } from "./queries";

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

export function ConnectionPage() {
	const { id = "" } = useParams();
	const connection = useConnections().data?.find((c) => c.id === id);
	const schema = useSchema(id);
	const [label, setLabel] = useState<string | null>(null);

	return (
		<div className="mx-auto flex h-full max-w-7xl flex-col gap-6 overflow-auto p-6">
			<header className="flex items-center gap-3">
				<h1 className="text-2xl font-semibold">
					{connection?.name ?? "Connection"}
				</h1>
				{connection && <Badge variant="outline">{connection.kind}</Badge>}
				<Button
					variant="outline"
					size="sm"
					className="ml-auto"
					onClick={() => void schema.refetch()}
				>
					Refresh
				</Button>
			</header>

			{schema.isPending ? (
				<div className="flex justify-center p-10">
					<Spinner />
				</div>
			) : schema.isError ? (
				<p role="alert" className="text-destructive">
					{problemMessage(schema.error)}
				</p>
			) : (
				<>
					<div className="grid gap-6 lg:grid-cols-2">
						<Labels
							title="Node labels"
							description="Choose one to see a sample."
							rows={schema.data.node_labels}
							selected={label}
							onSelect={setLabel}
						/>
						<Labels
							title="Relationship types"
							description="How the nodes connect."
							rows={schema.data.relationship_types}
						/>
					</div>
					{label && <Sample id={id} label={label} />}
				</>
			)}
		</div>
	);
}
