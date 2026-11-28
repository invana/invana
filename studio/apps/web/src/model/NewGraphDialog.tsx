/**
 * New Graph: a modal over whatever page is open, It
 * names a Graph over a graph database no Graph uses yet, then opens the Graph's
 * global model. Whether it is open lives in the URL (`?new-graph`), so Home's
 * start row and the header's "New Graph…" open the same modal:
 *
 *     const newGraph = useNewGraphRoute();
 *     newGraph.go();                 // open it over the current page
 *     newGraph.addDatabase(name);    // Settings › Add a connection, graph databases only
 *     newGraph.close();
 *
 * With no free graph database, **Add a database** goes to Settings and comes back with the new connection chosen and the
 * typed name kept.
 *
 * The way back is in the URL: `?settings=connections/new&for=new-graph&graph-name=…`
 * goes out, `?new-graph&graph-name=…&connection=<id>` comes back, so Back and a
 * reload keep it. `Shell` mounts `<NewGraphDialog />` once, beside Settings.
 */
import {
	type FieldConfig,
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useNavigate, useSearchParams } from "react-router";
import { useConnections, useFreeGraphDatabases } from "@/connections/queries";
import { FOR_PARAM, GRAPH_NAME_PARAM, SETTINGS_PARAM } from "@/settings/route";
import { modelPaths } from "./paths";
import { useCreateGraph } from "./queries";

export const NEW_GRAPH_PARAM = "new-graph";
const NAME_PARAM = GRAPH_NAME_PARAM;
const CONNECTION_PARAM = "connection";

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
	const route = useNewGraphRoute();
	if (!route.open) return null;
	return <NewGraphForm onClose={route.close} />;
}

function NewGraphForm({ onClose }: { onClose: () => void }) {
	const navigate = useNavigate();
	const [params] = useSearchParams();
	const route = useNewGraphRoute();
	const free = useFreeGraphDatabases();
	const connections = useConnections();
	const create = useCreateGraph();
	const options = free.data ?? [];
	const initial = params.get(CONNECTION_PARAM) ?? "";
	const form = useForm<FieldValues>({
		defaultValues: {
			graph: { name: params.get(NAME_PARAM) ?? "", connection: initial },
		},
	});
	const { name, connection: chosen } = form.watch("graph") as {
		name: string;
		connection: string;
	};
	const connection = options.some((c) => c.id === chosen) ? chosen : "";
	const hasSql =
		(connections.data ?? []).length > 0 &&
		!(connections.data ?? []).some((c) => c.category === "graph-database");
	const none = free.isSuccess && options.length === 0;

	const fields: FieldConfig[] = [
		{
			name: "name",
			type: "text",
			label: "Name",
			placeholder: "airways",
			autoFocus: true,
			colSpan: 2,
		},
		...(options.length > 0
			? ([
					{
						name: "connection",
						type: "radio",
						label: "Graph database",
						colSpan: 2,
						options: options.map((c) => ({
							label: c.name,
							value: c.id,
							description: `${c.kind} · ${c.address}`,
						})),
					},
				] satisfies FieldConfig[])
			: []),
	];

	const submit = form.handleSubmit(() =>
		create.mutate(
			{ name: name.trim(), connection_id: connection },
			{ onSuccess: (graph) => navigate(modelPaths.global(graph.name)) },
		),
	);

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent>
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>New Graph</DialogTitle>
								<DialogDescription>
									A Graph is the scope its models describe: one graph database,
									named.
								</DialogDescription>
							</DialogHeader>
							<FormField.ObjectField
								control={form.control}
								name="graph"
								fields={fields}
								labelPosition="top"
								columns={2}
							/>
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
											onClick={() => route.addDatabase(name.trim())}
										>
											Add a database
										</Button>
									</div>
								</div>
							)}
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
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
