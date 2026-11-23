/**
 * Settings › Connections: every saved connection, and for admins the means to
 * add, edit and delete them. Anyone may check one or open it.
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
	Badge,
	Button,
	Spinner,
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
import { ConnectionForm } from "./ConnectionForm";
import {
	type Connection,
	type ConnectionCheck,
	useCheck,
	useConnections,
	useConnectorKinds,
	useDeleteConnection,
} from "./queries";

export function ConnectionsSection({
	onOpen,
}: {
	onOpen: (connection: Connection) => void;
}) {
	const { user } = useAuth();
	const admin = user?.role === "admin";
	const connections = useConnections();
	const kinds = useConnectorKinds();
	const [editing, setEditing] = useState<Connection | "new" | null>(null);
	const [deleting, setDeleting] = useState<Connection | null>(null);
	const remove = useDeleteConnection();

	if (editing) {
		return (
			<ConnectionForm
				connection={editing === "new" ? undefined : editing}
				onDone={() => setEditing(null)}
			/>
		);
	}

	const title = (kind: string) =>
		kinds.data?.find((k) => k.kind === kind)?.title ?? kind;

	return (
		<div className="space-y-4">
			<div className="flex items-end justify-between gap-4">
				<p className="text-muted-foreground">
					The databases Invana reads. Only admins can change them.
				</p>
				{admin && (
					<Button onClick={() => setEditing("new")}>Add connection</Button>
				)}
			</div>

			{connections.isError ? (
				<p role="alert" className="text-destructive">
					{problemMessage(connections.error)}
				</p>
			) : connections.isPending ? (
				<div className="flex justify-center p-8">
					<Spinner />
				</div>
			) : connections.data.length === 0 ? (
				<p className="rounded-lg border border-dashed border-border p-8 text-center text-muted-foreground">
					No connections yet.
					{admin && " Add one to start reading a graph."}
				</p>
			) : (
				<div className="rounded-lg border border-border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Name</TableHead>
								<TableHead>Kind</TableHead>
								<TableHead>Status</TableHead>
								<TableHead className="text-right">Actions</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{connections.data.map((connection) => (
								<TableRow key={connection.id}>
									<TableCell className="font-medium">
										{connection.name}
									</TableCell>
									<TableCell>{title(connection.kind)}</TableCell>
									<TableCell>
										<CheckCell id={connection.id} />
									</TableCell>
									<TableCell className="space-x-1 text-right">
										<Button
											size="sm"
											variant="ghost"
											onClick={() => onOpen(connection)}
										>
											Open
										</Button>
										{admin && (
											<>
												<Button
													size="sm"
													variant="ghost"
													onClick={() => setEditing(connection)}
												>
													Edit
												</Button>
												<Button
													size="sm"
													variant="ghost"
													onClick={() => setDeleting(connection)}
												>
													Delete
												</Button>
											</>
										)}
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			)}

			<AlertDialog
				open={deleting !== null}
				onOpenChange={(open) => !open && setDeleting(null)}
			>
				<AlertDialogContent>
					<AlertDialogHeader>
						<AlertDialogTitle>Delete {deleting?.name}?</AlertDialogTitle>
						<AlertDialogDescription>
							Invana forgets this connection and its secrets. The database
							itself is not touched.
						</AlertDialogDescription>
					</AlertDialogHeader>
					<AlertDialogFooter>
						<AlertDialogCancel>Cancel</AlertDialogCancel>
						<AlertDialogAction
							onClick={() => deleting && remove.mutate(deleting.id)}
						>
							Delete
						</AlertDialogAction>
					</AlertDialogFooter>
				</AlertDialogContent>
			</AlertDialog>
		</div>
	);
}

function CheckCell({ id }: { id: string }) {
	const check = useCheck();
	const result: ConnectionCheck | undefined = check.data;
	if (check.isPending) return <Spinner />;
	if (!result) {
		return (
			<Button size="sm" variant="outline" onClick={() => check.mutate({ id })}>
				Check
			</Button>
		);
	}
	return (
		<Badge
			variant="soft"
			tone={result.ok ? "success" : "destructive"}
			title={result.error ?? result.version ?? undefined}
		>
			{result.ok ? `ok · ${result.latency_ms} ms` : "unreachable"}
		</Badge>
	);
}
