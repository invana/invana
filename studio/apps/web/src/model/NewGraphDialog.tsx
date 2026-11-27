/**
 * New Graph: a modal over whatever page is open, for modellers and admins. It
 * names a Graph over a graph database no Graph uses yet, then opens the Graph's
 * global model. Whether it is open lives in the URL (`?new-graph`), so Home's
 * start row and the header's "New Graph…" open the same modal:
 *
 *     const newGraph = useNewGraphRoute();
 *     newGraph.go();                 // open it over the current page
 *     newGraph.addDatabase(name);    // admins: Settings › Add a connection, graph databases only
 *     newGraph.close();
 *
 * | Who | With no free graph database |
 * |---|---|
 * | admin | **Add a database** goes to Settings and comes back with the new connection chosen and the typed name kept |
 * | modeller | **Add a database** is disabled: "Ask an admin to add a database" |
 * | analyst | New Graph is disabled where it is offered; the modal does not open |
 *
 * The way back is in the URL: `?settings=connections/new&for=new-graph&graph-name=…`
 * goes out, `?new-graph&graph-name=…&connection=<id>` comes back, so Back and a
 * reload keep it. `Shell` mounts `<NewGraphDialog />` once, beside Settings.
 */
import { Input, Label } from "@invana/forms";
import {
	BrandMark,
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useRole } from "@invana-studio/auth";
import { type FormEvent, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import {
	useConnections,
	useConnectors,
	useFreeGraphDatabases,
} from "@/connections/queries";
import { FOR_PARAM, GRAPH_NAME_PARAM, SETTINGS_PARAM } from "@/settings/route";
import { modelPaths } from "./paths";
import { useCreateGraph } from "./queries";

export const NEW_GRAPH_PARAM = "new-graph";
const NAME_PARAM = GRAPH_NAME_PARAM;
const CONNECTION_PARAM = "connection";

export const NEW_GRAPH_DISABLED_REASON =
	"Ask a modeller or an admin to create a Graph";

export function useNewGraphRoute() {
	const [params] = useSearchParams();
	const navigate = useNavigate();
	const set = (open: boolean) => {
		const updated = new URLSearchParams(params);
		if (open) updated.set(NEW_GRAPH_PARAM, "");
		else {
			updated.delete(NEW_GRAPH_PARAM);
			updated.delete(NAME_PARAM);
			updated.delete(CONNECTION_PARAM);
		}
		navigate({ search: updated.toString() });
	};
	return {
		open: params.has(NEW_GRAPH_PARAM),
		go: () => set(true),
		close: () => set(false),
		/** Leave for Settings › Add a connection, graph databases only, keeping what was typed. */
		addDatabase: (name = "") => {
			const updated = new URLSearchParams(params);
			updated.delete(NEW_GRAPH_PARAM);
			updated.delete(CONNECTION_PARAM);
			updated.set(FOR_PARAM, NEW_GRAPH_PARAM);
			if (name) updated.set(NAME_PARAM, name);
			else updated.delete(NAME_PARAM);
			updated.set(SETTINGS_PARAM, "connections/new");
			navigate({ search: updated.toString().replaceAll("%2F", "/") });
		},
	};
}

/** Back from Settings: reopen New Graph with the new connection chosen and the typed name kept. */
export function useReturnToNewGraph() {
	const [params] = useSearchParams();
	const navigate = useNavigate();
	return {
		active: params.get(FOR_PARAM) === NEW_GRAPH_PARAM,
		back: (connectionId: string) => {
			const updated = new URLSearchParams(params);
			updated.delete(SETTINGS_PARAM);
			updated.delete(FOR_PARAM);
			updated.set(NEW_GRAPH_PARAM, "");
			updated.set(CONNECTION_PARAM, connectionId);
			navigate({ search: updated.toString() });
		},
	};
}

export function NewGraphDialog() {
	const { canModel } = useRole();
	const route = useNewGraphRoute();
	if (!canModel || !route.open) return null;
	return <NewGraphForm onClose={route.close} />;
}

function NewGraphForm({ onClose }: { onClose: () => void }) {
	const navigate = useNavigate();
	const [params] = useSearchParams();
	const route = useNewGraphRoute();
	const { isAdmin } = useRole();
	const free = useFreeGraphDatabases();
	const connections = useConnections();
	const connectors = useConnectors();
	const create = useCreateGraph();
	const [name, setName] = useState(params.get(NAME_PARAM) ?? "");
	const [chosen, setChosen] = useState(params.get(CONNECTION_PARAM) ?? "");
	const options = free.data ?? [];
	const connection = options.some((c) => c.id === chosen) ? chosen : "";
	const hasSql =
		(connections.data ?? []).length > 0 &&
		!(connections.data ?? []).some((c) => c.category === "graph-database");
	const none = free.isSuccess && options.length === 0;

	const submit = (event: FormEvent) => {
		event.preventDefault();
		create.mutate(
			{ name: name.trim(), connection_id: connection },
			{ onSuccess: (graph) => navigate(modelPaths.global(graph.name)) },
		);
	};

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent>
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>New Graph</DialogTitle>
						<DialogDescription>
							A Graph is the scope its models describe: one graph database,
							named.
						</DialogDescription>
					</DialogHeader>
					<div className="grid gap-1.5">
						<Label htmlFor="graph-name">Name</Label>
						<Input
							id="graph-name"
							value={name}
							onChange={(e) => setName(e.target.value)}
							placeholder="airways"
							autoFocus
						/>
					</div>
					<fieldset className="grid gap-2">
						<legend className="pb-1.5 text-sm">Graph database</legend>
						{none && (
							<div className="grid gap-2 rounded-control border border-dashed p-3">
								<p className="text-muted-foreground text-sm">
									{hasSql
										? "A Graph is held by a graph database. Add one, or load this SQL data into one."
										: "No graph database is free. A Graph is held by a graph database no other Graph uses."}
								</p>
								<div className="flex items-center gap-2">
									<Button
										type="button"
										variant="outline"
										size="sm"
										disabled={!isAdmin}
										onClick={() => route.addDatabase(name.trim())}
									>
										Add a database
									</Button>
									{!isAdmin && (
										<span className="text-muted-foreground text-sm">
											Ask an admin to add a database
										</span>
									)}
								</div>
							</div>
						)}
						{options.map((c) => (
							<label
								key={c.id}
								className="flex cursor-pointer items-center gap-3 rounded-control border p-2.5 has-[:checked]:border-primary has-[:checked]:bg-secondary"
							>
								<input
									type="radio"
									name="connection"
									checked={connection === c.id}
									onChange={() => setChosen(c.id)}
									className="accent-primary"
								/>
								<BrandMark
									name={c.kind}
									src={connectors.data?.find((k) => k.kind === c.kind)?.icon}
									size="sm"
								/>
								<span className="flex-1 font-semibold">{c.name}</span>
								<span className="text-muted-foreground text-sm">
									{c.kind} · {c.address}
								</span>
							</label>
						))}
					</fieldset>
					{create.isError && (
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(create.error)}
						</p>
					)}
					<DialogFooter>
						<Button type="button" variant="outline" onClick={onClose}>
							Cancel
						</Button>
						<Button
							type="submit"
							disabled={!name.trim() || !connection || create.isPending}
						>
							Create Graph
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}
