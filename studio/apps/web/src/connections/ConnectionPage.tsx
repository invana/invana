/**
 * Settings › Connections › one connection: Connections › {category} › {name},
 * its state and Check again, then its tabs, each at
 * `?settings=connections/<id>/<tab>`. Overview shows the last check, what the
 * connection holds and its use (a board the engine fills), and the Graphs over
 * it; the category's tabs come from its connector's capabilities; Tools has a
 * switch per tool; Usage is the engine's Usage board; Settings
 * changes it; Advanced deletes it.
 */

import type { AnyBoardSpec } from "@invana/boards";
import { Board } from "@invana/boards";
import {
	BrandMark,
	Button,
	CheckResult,
	ConfirmDeleteInline,
	PropertyList,
	PropertyRow,
	RecordHeader,
	StatusDot,
	Tabs,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { connectorIcon } from "@invana-studio/connector-icons";
import { useState } from "react";
import { useNavigate } from "react-router";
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
	useConnectionDeleteImpact,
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
	mark,
	go,
}: {
	id: string;
	tab?: string;
	/** The switch a refusal sent the person to, on the Tools or LLMs tab: marked. */
	mark?: string;
	go: (path: string) => void;
}) {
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
	const tabs = tabsFor(connector);
	const open: Tab = tabs.find((t) => t.key === tab)?.key ?? "overview";
	const list = () => go("connections");
	const last = connection.last_check;

	return (
		<div className="flex flex-col gap-4">
			<div className="flex items-center gap-3">
				<BrandMark
					name={title}
					src={connectorIcon(connection.kind, connector?.icon)}
					size="sm"
				/>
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
			{open === "llms" && <LlmsTab id={id} mark={mark} />}
			{open === "tools" && <Tools id={id} mark={mark} />}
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
				<Advanced connection={connection} onDeleted={list} go={go} />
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
 * box into the kit's confirmation, in place, rather than a dialog over the
 * Settings dialog. It reads the engine's delete-impact: the Graph and LLM
 * defaults that use it block the delete, each linking to where it is let go,
 * and the name is typed before Delete turns on.
 */
function Advanced({
	connection,
	onDeleted,
	go,
}: {
	connection: Connection;
	onDeleted: () => void;
	go: (path: string) => void;
}) {
	const [confirming, setConfirming] = useState(false);
	const navigate = useNavigate();
	const impact = useConnectionDeleteImpact(connection.id, confirming);
	const remove = useDeleteConnection();
	const forgets =
		"Invana forgets this connection and its secrets. The source itself is not touched.";
	const graphsOn = impact.data?.blocked_by.some((b) => b.kind === "graph");
	const situation = graphsOn
		? "A Graph needs its database. Move or delete the Graphs first."
		: forgets;
	const cancel = () => {
		setConfirming(false);
		remove.reset();
	};
	return (
		<div className="mx-auto flex min-h-[50vh] w-full max-w-[40rem] flex-col justify-center">
			{confirming ? (
				<ConfirmDeleteInline
					title={`Delete connection ${connection.name}?`}
					description={
						impact.isError ? problemMessage(impact.error) : situation
					}
					blockedNote={
						graphsOn
							? "Delete turns on when no Graph is on it."
							: "Delete turns on when nothing uses it."
					}
					goesWith={impact.data?.goes_with.map((g) => ({
						kind: GOES_WITH[g.kind] ?? g.kind,
						count: g.count.toLocaleString(),
						names: g.names.length ? g.names.join(" · ") : "—",
					}))}
					blockedBy={impact.data?.blocked_by.map((b) => ({
						key: `${b.kind}:${b.id}`,
						name: b.name,
						kind: b.kind === "graph" ? "Graph" : "LLM default",
						fix:
							b.kind === "graph"
								? "Delete or re-point it"
								: "Change the default",
						onSelect: () =>
							b.kind === "graph"
								? navigate(`/g/${encodeURIComponent(b.name)}/model`)
								: go("assistant"),
					}))}
					confirmName={connection.name}
					pending={remove.isPending || impact.isPending}
					error={remove.error ? problemMessage(remove.error) : undefined}
					onCancel={cancel}
					onConfirm={() =>
						remove.mutate(connection.id, {
							onSuccess: onDeleted,
							onError: () => void impact.refetch(),
						})
					}
				/>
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

const GOES_WITH: Record<string, string> = {
	sign_in: "Sign-in tokens",
	llm: "LLMs",
	tool: "Tool switches",
	storage_setting: "Storage settings",
};
