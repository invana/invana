/**
 * Settings › Connections: which screen the URL's path names.
 *
 * | Path               | Screen                            |
 * |--------------------|-----------------------------------|
 * | (none)             | the connections, by category      |
 * | `new`              | add a connection: every connector |
 * | `new/<kind>`       | a new connection of `kind`        |
 * | `<id>[/<tab>]`     | one connection, on one tab        |
 *
 * Adding is for admins; a member who opens one of those paths sees the
 * connections instead.
 */

import { useRole } from "@invana-studio/auth";
import { ConnectionForm } from "./ConnectionForm";
import { ConnectionPage } from "./ConnectionPage";
import { ConnectionsSection } from "./ConnectionsSection";
import { ConnectorCatalog } from "./ConnectorCatalog";

export function ConnectionsSettings({
	path,
	go,
}: {
	path: string[];
	go: (path: string) => void;
}) {
	const { isAdmin } = useRole();
	const list = () => go("connections");
	const [first, second] = path[0] === "new" && !isAdmin ? [] : path;

	if (first === "new" && second) {
		return (
			<ConnectionForm
				kind={second}
				onSaved={(id) => go(`connections/${id}`)}
				onCancel={list}
				onBack={list}
				onChange={() => go("connections/new")}
			/>
		);
	}
	if (first === "new") {
		return (
			<ConnectorCatalog
				onPick={(kind) => go(`connections/new/${kind}`)}
				onBack={list}
			/>
		);
	}
	if (first) {
		return <ConnectionPage id={first} tab={second} go={go} />;
	}
	return <ConnectionsSection go={go} />;
}
