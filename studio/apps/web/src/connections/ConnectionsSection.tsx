/**
 * Settings › Connections: every saved connection, with its connector's mark,
 * its state from its last check, and its address. Admins add one from here
 * (New connection opens the catalog) and change or delete one from its ⋯.
 */

import {
	AlertDialog,
	AlertDialogAction,
	AlertDialogCancel,
	AlertDialogContent,
	AlertDialogDescription,
	AlertDialogFooter,
	AlertDialogHeader,
	AlertDialogTitle,
	BrandMark,
	Button,
	CatalogItem,
	EmptyState,
	OverflowMenu,
	SearchInput,
	Spinner,
	StatusDot,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useAuth } from "@invana-studio/auth";
import { useState } from "react";
import {
	type Connection,
	useCheck,
	useConnections,
	useConnectors,
	useDeleteConnection,
} from "./queries";
import { ago, checkLabel, checkTone } from "./status";

export function ConnectionsSection({ go }: { go: (path: string) => void }) {
	const { user } = useAuth();
	const admin = user?.role === "admin";
	const connections = useConnections();
	const connectors = useConnectors();
	const check = useCheck();
	const [filter, setFilter] = useState("");
	const [deleting, setDeleting] = useState<Connection | null>(null);

	const connector = (kind: string) =>
		connectors.data?.find((c) => c.kind === kind);
	const title = (kind: string) => connector(kind)?.title ?? kind;

	if (connections.isError) {
		return (
			<p role="alert" className="text-destructive">
				{problemMessage(connections.error)}
			</p>
		);
	}
	if (connections.isPending) {
		return (
			<div className="flex justify-center p-8">
				<Spinner />
			</div>
		);
	}
	if (connections.data.length === 0) {
		return (
			<EmptyState
				title="No connections yet"
				description={
					admin
						? "Connect a graph database to start reading it."
						: "Ask an admin to add one."
				}
				actions={
					admin && (
						<Button onClick={() => go("connections/new")}>
							New connection
						</Button>
					)
				}
			/>
		);
	}

	const needle = filter.trim().toLowerCase();
	const shown = connections.data.filter((c) =>
		[c.name, title(c.kind), c.address ?? ""].some((text) =>
			text.toLowerCase().includes(needle),
		),
	);

	return (
		<div className="space-y-4">
			<div className="flex items-center gap-2">
				<SearchInput
					aria-label="Filter connections"
					placeholder="Filter connections"
					value={filter}
					onChange={setFilter}
				/>
				{admin && (
					<Button onClick={() => go("connections/new")}>New connection</Button>
				)}
			</div>

			<div>
				{shown.map((connection) => {
					const last = connection.last_check;
					return (
						<CatalogItem
							key={connection.id}
							media={
								<BrandMark
									name={title(connection.kind)}
									src={connector(connection.kind)?.icon}
								/>
							}
							title={connection.name}
							titleMark={
								<StatusDot tone={checkTone(last)} label={checkLabel(last)} />
							}
							meta={[
								title(connection.kind),
								last && !last.ok
									? `unreachable · ${ago(last.checked_at)}`
									: connection.address,
							]}
							onOpen={() => go(`connections/${connection.id}`)}
							menu={
								<OverflowMenu
									label={`More for ${connection.name}`}
									items={[
										{
											key: "open",
											label: "Open",
											onSelect: () => go(`connections/${connection.id}`),
										},
										{
											key: "check",
											label: "Check",
											onSelect: () => check.mutate({ id: connection.id }),
										},
										...(admin
											? [
													{
														key: "edit",
														label: "Edit",
														onSelect: () =>
															go(`connections/${connection.id}/edit`),
													},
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
					);
				})}
				{shown.length === 0 && (
					<p className="p-4 text-center text-muted-foreground">
						No connection matches “{filter}”.
					</p>
				)}
			</div>

			<DeleteConnection
				connection={deleting}
				onClose={() => setDeleting(null)}
			/>
		</div>
	);
}

/** Asks before deleting a connection; the database itself is never touched. */
export function DeleteConnection({
	connection,
	onClose,
	onDeleted,
}: {
	connection: Connection | null;
	onClose: () => void;
	onDeleted?: () => void;
}) {
	const remove = useDeleteConnection();
	return (
		<AlertDialog
			open={connection !== null}
			onOpenChange={(open) => !open && onClose()}
		>
			<AlertDialogContent>
				<AlertDialogHeader>
					<AlertDialogTitle>Delete {connection?.name}?</AlertDialogTitle>
					<AlertDialogDescription>
						Invana forgets this connection and its secrets. The database itself
						is not touched.
					</AlertDialogDescription>
				</AlertDialogHeader>
				<AlertDialogFooter>
					<AlertDialogCancel>Cancel</AlertDialogCancel>
					<AlertDialogAction
						onClick={() =>
							connection &&
							remove.mutate(connection.id, { onSuccess: onDeleted })
						}
					>
						Delete
					</AlertDialogAction>
				</AlertDialogFooter>
			</AlertDialogContent>
		</AlertDialog>
	);
}
