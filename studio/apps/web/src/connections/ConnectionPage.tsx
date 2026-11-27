/**
 * Settings › Connections › one connection: Connections › {category} › {name},
 * its state and Check again, then its tabs, each at
 * `?settings=connections/<id>/<tab>`. Overview shows the last check, what the
 * connection holds and its use (a board the engine fills), and the Graphs over
 * it; the category's tabs come from its connector's capabilities; Tools has a
 * switch per role; Usage (admins) is the engine's Usage board; Settings
 * (admins) changes it; Advanced (admins) deletes it. A tab the user may not
 * see opens Overview.
 */

import type { AnyBoardSpec } from "@invana/boards";
import { Board } from "@invana/boards";
import {
	BrandMark,
	Button,
	CheckResult,
	PropertyList,
	PropertyRow,
	RecordHeader,
	StatusDot,
	Tabs,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import { TriangleAlert } from "lucide-react";
import { useState } from "react";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { ConnectionForm } from "./ConnectionForm";
import { CATEGORIES, datasetsLabel, type Tab, tabsFor } from "./categories";
import { DatasetsTab } from "./DatasetsTab";
import { IndexesTab, SampleTab, SchemaTab } from "./GraphTabs";
import { LlmsTab } from "./LlmsTab";
import {
	type BoardTab,
	type Connection,
	useBoard,
	useCheck,
	useConnections,
	useConnectors,
	useDeleteConnection,
	useGraphs,
	useStats,
} from "./queries";
import { ago, checkLabel, checkTone, ms } from "./status";
import { Tools } from "./Tools";

export function ConnectionPage({
	id,
	tab,
	go,
}: {
	id: string;
	tab?: string;
	go: (path: string) => void;
}) {
	const { isAdmin: admin } = useRole();
	const connections = useConnections();
	const connection = connections.data?.find((c) => c.id === id);
	const connector = useConnectors().data?.find(
		(c) => c.kind === connection?.kind,
	);
	const check = useCheck();

	if (connections.isPending) return <Loading />;
	if (connections.isError) {
		return (
			<ErrorAlert
				error={connections.error}
				onRetry={() => void connections.refetch()}
			/>
		);
	}
	if (!connection) {
		return (
			<NotFound
				thing="Connection"
				backTo="?settings=connections"
				backLabel="Connections"
			/>
		);
	}
	const title = connector?.title ?? connection.kind;
	const tabs = tabsFor(connector, admin);
	const open: Tab = tabs.find((t) => t.key === tab)?.key ?? "overview";
	const list = () => go("connections");
	const last = connection.last_check;

	return (
		<div className="flex flex-col gap-4">
			<div className="flex items-center gap-3">
				<BrandMark name={title} src={connector?.icon} size="sm" />
				<RecordHeader
					variant="page"
					className="flex-1 px-0"
					crumbs={[
						{ label: "Connections", onClick: list },
						{
							label: connector ? CATEGORIES[connector.category] : "—",
							onClick: list,
						},
						connection.name,
					]}
					chips={<StatusDot tone={checkTone(last)} label={checkLabel(last)} />}
					actions={
						<Button
							size="sm"
							variant="outline"
							onClick={() => check.mutate({ id })}
							disabled={check.isPending}
						>
							{check.isPending ? "Checking…" : "Check again"}
						</Button>
					}
				/>
			</div>

			<Tabs
				value={open}
				onValueChange={(next) => go(`connections/${id}/${next}`)}
			>
				<TabsList className="w-full justify-start">
					{tabs.map((t) => (
						<TabsTrigger
							key={t.key}
							value={t.key}
							className={t.key === "advanced" ? "ml-auto" : undefined}
						>
							{t.label}
						</TabsTrigger>
					))}
				</TabsList>
			</Tabs>

			{open === "overview" && (
				<Overview
					connection={connection}
					version={last?.version ?? title}
					checking={check.isPending}
				/>
			)}
			{open === "schema" && <SchemaTab id={id} />}
			{open === "sample" && <SampleTab id={id} />}
			{open === "indexes" && <IndexesTab id={id} />}
			{open === "datasets" && (
				<DatasetsTab id={id} label={datasetsLabel(connector)} />
			)}
			{open === "llms" && <LlmsTab id={id} admin={admin} />}
			{open === "tools" && <Tools id={id} admin={admin} />}
			{open === "usage" && (
				<>
					<div className="flex justify-end">
						<Button
							size="sm"
							variant="outline"
							onClick={() => go(`calls/${id}`)}
						>
							View calls
						</Button>
					</div>
					<ConnectionBoard id={id} tab="usage" />
				</>
			)}
			{open === "settings" && (
				<ConnectionForm
					kind={connection.kind}
					connection={connection}
					onSaved={() => go(`connections/${id}`)}
					onCancel={() => go(`connections/${id}`)}
				/>
			)}
			{open === "advanced" && (
				<Advanced connection={connection} onDeleted={list} />
			)}
		</div>
	);
}

function Overview({
	connection,
	version,
	checking,
}: {
	connection: Connection;
	version: string;
	checking: boolean;
}) {
	const stats = useStats(connection.id);
	const graphs = useGraphs();
	const last = connection.last_check;
	const over = (graphs.data ?? []).filter(
		(g) => g.connection_id === connection.id,
	);

	return (
		<div className="flex flex-col gap-4">
			{last || checking ? (
				<CheckResult
					status={checking ? "checking" : last?.ok ? "ok" : "failed"}
					title={checking ? undefined : checkLabel(last)}
					details={
						last && !checking
							? [
									last.ok && last.version,
									last.ok && last.latency_ms != null && ms(last.latency_ms),
									`checked ${ago(last.checked_at)}`,
								]
							: undefined
					}
					error={last?.error}
				/>
			) : (
				<p className="text-muted-foreground">Not checked yet.</p>
			)}
			{stats.isError && connection.stats?.read_at && (
				<p className="text-muted-foreground">
					The source did not answer; these figures are from{" "}
					{ago(connection.stats.read_at)}.
				</p>
			)}
			{!stats.isPending && (
				<ConnectionBoard
					id={connection.id}
					tab="overview"
					version={stats.dataUpdatedAt}
				/>
			)}
			<PropertyList>
				<PropertyRow label="Connector">{version}</PropertyRow>
				{connection.address && (
					<PropertyRow label="Address" mono>
						{connection.address}
					</PropertyRow>
				)}
				<PropertyRow label="Used by">
					{over.length > 0
						? over.map((g) => `Graph ${g.name}`).join(", ")
						: "Nothing yet"}
				</PropertyRow>
			</PropertyList>
		</div>
	);
}

/** A board the engine filled for this connection; Studio draws it and knows nothing of its category. */
function ConnectionBoard({
	id,
	tab,
	version,
}: {
	id: string;
	tab: BoardTab;
	version?: number;
}) {
	const board = useBoard(id, tab, version);
	if (board.isError) {
		return (
			<ErrorAlert error={board.error} onRetry={() => void board.refetch()} />
		);
	}
	if (!board.data) return <Loading />;
	const spec = board.data as unknown as AnyBoardSpec;
	if (spec.rows.length === 0) {
		return (
			<p className="text-muted-foreground">
				{tab === "usage"
					? "Not used in the last 30 days."
					: "Nothing read from the source yet."}
			</p>
		);
	}
	return <Board spec={spec} />;
}

/**
 * What cannot be undone: deleting the connection. Delete connection turns the
 * box into its own confirmation, in place, rather than a dialog over the
 * Settings dialog.
 */
function Advanced({
	connection,
	onDeleted,
}: {
	connection: Connection;
	onDeleted: () => void;
}) {
	const [confirming, setConfirming] = useState(false);
	const remove = useDeleteConnection();
	const forgets =
		"Invana forgets this connection and its secrets. The source itself is not touched.";
	return (
		<div className="mx-auto flex min-h-[50vh] w-full max-w-[40rem] flex-col justify-center">
			{confirming ? (
				<section
					aria-label={`Delete ${connection.name}?`}
					className="flex flex-col gap-4 rounded-md border border-destructive p-4"
				>
					<div className="flex items-start gap-3">
						<TriangleAlert
							aria-hidden
							className="mt-0.5 size-5 shrink-0 text-destructive"
						/>
						<span className="flex flex-col gap-1">
							<strong>Delete {connection.name}?</strong>
							<span className="text-muted-foreground">
								This cannot be undone. {forgets} Anything that uses this
								connection, such as a Graph, a load or a tool, may stop working.
							</span>
						</span>
					</div>
					{remove.error && (
						<ErrorAlert error={remove.error} title="That didn't work" />
					)}
					<div className="flex justify-end gap-2">
						<Button
							variant="outline"
							onClick={() => setConfirming(false)}
							disabled={remove.isPending}
						>
							Cancel
						</Button>
						<Button
							variant="destructive"
							onClick={() =>
								remove.mutate(connection.id, { onSuccess: onDeleted })
							}
							disabled={remove.isPending}
						>
							{remove.isPending ? "Deleting…" : "Delete"}
						</Button>
					</div>
				</section>
			) : (
				<div className="flex items-center justify-between gap-4 rounded-md border border-destructive/40 p-4">
					<span className="text-muted-foreground">{forgets}</span>
					<Button variant="destructive" onClick={() => setConfirming(true)}>
						Delete connection
					</Button>
				</div>
			)}
		</div>
	);
}
