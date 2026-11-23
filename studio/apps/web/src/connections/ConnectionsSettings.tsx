/**
 * Settings › Connections: which screen the URL's path names.
 *
 * | Path               | Screen                       |
 * |--------------------|------------------------------|
 * | (none)             | the connections              |
 * | `new`              | choose a connector           |
 * | `new/<kind>`       | a new connection of `kind`   |
 * | `<id>`             | one connection               |
 * | `<id>/edit`        | change it                    |
 *
 * Adding and changing are for admins; a member who opens one of those paths
 * sees the connections instead.
 */

import { useAuth } from "@invana-studio/auth";
import { ConnectionDetail } from "./ConnectionDetail";
import { ConnectionForm } from "./ConnectionForm";
import { ConnectionsSection } from "./ConnectionsSection";
import { ConnectorCatalog } from "./ConnectorCatalog";
import { useConnections } from "./queries";

export function ConnectionsSettings({
	path,
	go,
}: {
	path: string[];
	go: (path: string) => void;
}) {
	const { user } = useAuth();
	const list = () => go("connections");
	const open = (id: string) => go(`connections/${id}`);
	const changes = path[0] === "new" || path[1] === "edit";
	const [first, second] = changes && user?.role !== "admin" ? [] : path;

	if (first === "new" && second) {
		return <ConnectionForm kind={second} onSaved={open} onCancel={list} />;
	}
	if (first === "new") {
		return (
			<ConnectorCatalog
				onPick={(kind) => go(`connections/new/${kind}`)}
				onBack={list}
			/>
		);
	}
	if (first && second === "edit") {
		return <EditConnection id={first} onDone={open} onBack={list} />;
	}
	if (first) {
		return (
			<ConnectionDetail
				id={first}
				onBack={list}
				onEdit={() => go(`connections/${first}/edit`)}
			/>
		);
	}
	return <ConnectionsSection go={go} />;
}

function EditConnection({
	id,
	onDone,
	onBack,
}: {
	id: string;
	onDone: (id: string) => void;
	onBack: () => void;
}) {
	const connection = useConnections().data?.find((c) => c.id === id);
	if (!connection) return null;
	return (
		<ConnectionForm
			kind={connection.kind}
			connection={connection}
			onSaved={onDone}
			onCancel={() => onDone(id)}
			onBack={onBack}
		/>
	);
}
