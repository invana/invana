/**
 * Settings › Connections › one connection: its connector, address and last
 * check, then what its graph holds by label and, for admins, sample nodes of the
 * label chosen (a diagnostic outside any World), or the tools it offers, as its connector's capabilities allow. ⋯ checks it again, and for
 * admins edits or deletes it. Drawing the graph comes with Explore.
 */

import {
	BrandMark,
	Button,
	Card,
	CardContent,
	CardDescription,
	CardHeader,
	CardTitle,
	CheckResult,
	OverflowMenu,
	PropertyList,
	PropertyRow,
	RecordHeader,
	Spinner,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useAuth } from "@invana-studio/auth";
import { useState } from "react";
import { DeleteConnection } from "./ConnectionsSection";
import {
	type Connection,
	type Connector,
	useCheck,
	useConnections,
	useConnectors,
	useSample,
	useSchema,
} from "./queries";
import { ago, checkLabel, checkTone, ms } from "./status";
import { Tools } from "./Tools";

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

export function ConnectionDetail({
	id,
	onBack,
	onEdit,
}: {
	id: string;
	onBack: () => void;
	onEdit: () => void;
}) {
	const { user } = useAuth();
	const admin = user?.role === "admin";
	const connections = useConnections();
	const connection = connections.data?.find((c) => c.id === id);
	const connector = useConnectors().data?.find(
		(c) => c.kind === connection?.kind,
	);
	const check = useCheck();
	const [deleting, setDeleting] = useState<Connection | null>(null);

	if (connections.isPending) {
		return (
			<div className="flex justify-center p-10">
				<Spinner />
			</div>
		);
	}
	if (!connection) {
		return (
			<p role="alert" className="text-destructive">
				This connection no longer exists.
			</p>
		);
	}
	const title = connector?.title ?? connection.kind;
	const last = connection.last_check;
	const runCheck = () => check.mutate({ id });

	return (
		<div className="flex flex-col gap-6">
			<div className="flex items-center gap-3">
				<BrandMark name={title} src={connector?.icon} size="sm" />
				<RecordHeader
					variant="page"
					className="flex-1 px-0"
					crumbs={[{ label: "Connections", onClick: onBack }, connection.name]}
					chips={<StatusDot tone={checkTone(last)} label={checkLabel(last)} />}
					actions={
						<OverflowMenu
							label={`More for ${connection.name}`}
							items={[
								{ key: "check", label: "Check", onSelect: runCheck },
								...(admin
									? [
											{ key: "edit", label: "Edit", onSelect: onEdit },
											{
												key: "delete",
												label: "Delete",
												destructive: true,
												separatorBefore: true,
												onSelect: () => setDeleting(connection),
											},
										]
									: []),
							]}
						/>
					}
				/>
			</div>

			<PropertyList>
				<PropertyRow label="Connector">{last?.version ?? title}</PropertyRow>
				{connection.address && (
					<PropertyRow label="Address" mono>
						{connection.address}
					</PropertyRow>
				)}
			</PropertyList>

			{last || check.isPending ? (
				<CheckResult
					status={check.isPending ? "checking" : last?.ok ? "ok" : "failed"}
					title={check.isPending ? undefined : checkLabel(last)}
					details={
						last && !check.isPending
							? [
									last.ok && last.latency_ms != null && ms(last.latency_ms),
									`checked ${ago(last.checked_at)}`,
								]
							: undefined
					}
					error={last?.error}
					action={
						<Button
							size="sm"
							variant="outline"
							onClick={runCheck}
							disabled={check.isPending}
						>
							Check again
						</Button>
					}
				/>
			) : (
				<div className="flex items-center justify-between gap-2 text-muted-foreground">
					Not checked yet.
					<Button size="sm" variant="outline" onClick={runCheck}>
						Check
					</Button>
				</div>
			)}

			<Graph id={id} connector={connector} admin={admin} />
			{connector?.capabilities.includes("tools") && (
				<Tools id={id} admin={admin} />
			)}

			<DeleteConnection
				connection={deleting}
				onClose={() => setDeleting(null)}
				onDeleted={onBack}
			/>
		</div>
	);
}

/** The schema and, for an admin, a sample, when the connector offers them; data is otherwise read through a World. */
function Graph({
	id,
	connector,
	admin,
}: {
	id: string;
	connector?: Connector;
	admin: boolean;
}) {
	const capable = (name: Connector["capabilities"][number]) =>
		(connector?.capabilities.includes(name) ?? false) &&
		(name !== "sample" || admin);
	const schema = useSchema(id, capable("schema"));
	const [label, setLabel] = useState<string | null>(null);

	if (!capable("schema")) return null;
	if (schema.isPending) {
		return (
			<div className="flex justify-center p-10">
				<Spinner />
			</div>
		);
	}
	if (schema.isError) {
		return (
			<p role="alert" className="text-destructive">
				{problemMessage(schema.error)}
			</p>
		);
	}
	return (
		<>
			<div className="grid gap-6">
				<Labels
					title="Node labels"
					description={
						capable("sample")
							? "Choose one to see a sample."
							: "What the graph holds."
					}
					rows={schema.data.node_labels}
					selected={label}
					onSelect={capable("sample") ? setLabel : undefined}
				/>
				<Labels
					title="Relationship types"
					description="How the nodes connect."
					rows={schema.data.relationship_types}
				/>
			</div>
			{label && <Sample id={id} label={label} />}
		</>
	);
}
