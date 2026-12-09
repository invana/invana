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
 * Opened from New Graph (`for=new-graph` in the URL), the
 * catalog lists graph databases only, and saving returns to New Graph with the
 * new connection chosen.
 */

import { useState } from "react";
import { useReturnToNewGraph } from "@/model/NewGraphDialog";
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
	const forNewGraph = useReturnToNewGraph();
	const [graphDatabasesOnly, setGraphDatabasesOnly] = useState(true);
	const list = () => go("connections");
	const [first, second, ...rest] = path;

	if (first === "new" && second) {
		return (
			<ConnectionForm
				kind={second}
				onSaved={(id) =>
					forNewGraph.active ? forNewGraph.back(id) : go(`connections/${id}`)
				}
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
				onlyGraphDatabases={forNewGraph.active && graphDatabasesOnly}
				onShowEvery={() => setGraphDatabasesOnly(false)}
			/>
		);
	}
	if (first) {
		// A switch's name may hold `/` (`qwen/qwen3`): what follows the tab is the one to mark.
		return (
			<ConnectionPage
				id={first}
				tab={second}
				mark={rest.join("/") || undefined}
				go={go}
			/>
		);
	}
	return <ConnectionsSection go={go} />;
}
