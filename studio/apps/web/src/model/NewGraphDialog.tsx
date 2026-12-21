/**
 * New Graph: a modal over whatever page is open. It
 * names a Graph over a graph database no Graph uses yet, then opens the Graph's
 * global model. Whether it is open lives in the URL (`?new-graph`), so Home's
 * start row and the header's "New Graph…" open the same modal:
 *
 *     const newGraph = useNewGraphRoute();
 *     newGraph.go();                 // open it over the current page
 *     newGraph.addDatabase(name, description); // Settings › Add a connection, graph databases only
 *     newGraph.close();
 *
 * With no free graph database, **Add a database** goes to Settings and comes back with the new connection chosen and the
 * typed name and description kept.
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
	Alert,
	Badge,
	BrandMark,
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	EmptyState,
	ItemContent,
	ItemDescription,
	ItemMedia,
	ItemTitle,
} from "@invana/ui";
import { connectorIcon } from "@invana-studio/connector-icons";
import { Check, Database, Plus } from "lucide-react";
import { useEffect } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { ProblemAlert } from "@/app/ProblemAlert";
import { CATEGORIES, holds } from "@/connections/categories";
import {
	type Connection,
	useConnections,
	useConnectors,
	useFreeGraphDatabases,
} from "@/connections/queries";
import { ago } from "@/connections/status";
import {
	FOR_PARAM,
	GRAPH_DESCRIPTION_PARAM,
	GRAPH_NAME_PARAM,
	SETTINGS_PARAM,
} from "@/settings/route";
import { modelPaths } from "./paths";
import { useCreateGraph } from "./queries";

export const NEW_GRAPH_PARAM = "new-graph";
const NAME_PARAM = GRAPH_NAME_PARAM;
const DESCRIPTION_PARAM = GRAPH_DESCRIPTION_PARAM;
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
			updated.delete(DESCRIPTION_PARAM);
			updated.delete(CONNECTION_PARAM);
		}
		navigate({ search: updated.toString() });
	};
	return {
		open: params.has(NEW_GRAPH_PARAM),
		go: () => set(true),
		close: () => set(false),
		/** Leave for Settings › Add a connection, graph databases only, keeping what was typed. */
		addDatabase: (name = "", description = "") => {
			const updated = new URLSearchParams(params);
			updated.delete(NEW_GRAPH_PARAM);
			updated.delete(CONNECTION_PARAM);
			updated.set(FOR_PARAM, NEW_GRAPH_PARAM);
			if (name) updated.set(NAME_PARAM, name);
			else updated.delete(NAME_PARAM);
			if (description) updated.set(DESCRIPTION_PARAM, description);
			else updated.delete(DESCRIPTION_PARAM);
			updated.set(SETTINGS_PARAM, "connections/new");
			navigate({ search: updated.toString().replaceAll("%2F", "/") });
		},
	};
}

/** Back from Settings: reopen New Graph with the new connection chosen and the typed name and description kept. */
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

/** Two letters for a connection's avatar: its kind's first two. */

/** How a connection's last check reads on its card: "healthy", "unreachable", "not checked yet". */
function health(check: Connection["last_check"]) {
	if (!check) return "not checked yet";
	return check.ok ? "healthy" : "unreachable";
}

/** "added today" for a connection saved today, else "added 3 days ago". */
function added(iso: string) {
	return new Date(iso).toDateString() === new Date().toDateString()
		? "added today"
		: `added ${ago(iso)}`;
}

/** One free graph database as a radio card: all of it from the connection the engine sent. */
function DatabaseCard({
	connection,
	title,
	icon,
	checked,
	fresh,
	onSelect,
}: {
	connection: Connection;
	title: string;
	/** The connector's logo: the bundled one, else the engine's. */
	icon?: string;
	checked: boolean;
	fresh: boolean;
	onSelect: () => void;
}) {
	const version = connection.last_check?.version;
	const figures = holds(connection.stats, true);
	return (
		<label className="flex cursor-pointer items-center gap-3 rounded-control border p-3 has-[:checked]:border-primary has-[:checked]:bg-primary/5">
			<input
				type="radio"
				name="graph-database"
				className="accent-primary"
				checked={checked}
				onChange={onSelect}
			/>
			<ItemMedia>
				<BrandMark name={title} src={icon} size="sm" />
			</ItemMedia>
			<ItemContent className="min-w-0">
				<ItemTitle>
					{connection.name}
					<span className="font-normal text-muted-foreground">
						{" · "}
						{version ? `${title} ${version}` : title}
					</span>
				</ItemTitle>
				<ItemDescription className="truncate">
					{connection.address && (
						<span className="font-mono">{connection.address} · </span>
					)}
					{health(connection.last_check)}
					{connection.stats ? ` · ${figures}` : ""}
				</ItemDescription>
			</ItemContent>
			{fresh ? (
				<Badge tone="success" variant="soft">
					<Check /> Added just now
				</Badge>
			) : (
				<span className="shrink-0 text-muted-foreground text-sm">
					{added(connection.created_at)}
				</span>
			)}
		</label>
	);
}

function NewGraphForm({ onClose }: { onClose: () => void }) {
	const navigate = useNavigate();
	const [params] = useSearchParams();
	const route = useNewGraphRoute();
	const free = useFreeGraphDatabases();
	const connections = useConnections();
	const connectors = useConnectors();
	const create = useCreateGraph();
	const options = free.data ?? [];
	const returned = params.get(CONNECTION_PARAM) ?? "";
	const form = useForm<FieldValues>({
		defaultValues: {
			graph: {
				name: params.get(NAME_PARAM) ?? "",
				description: params.get(DESCRIPTION_PARAM) ?? "",
				connection: returned,
			},
		},
	});
	const {
		name,
		description,
		connection: chosen,
	} = form.watch("graph") as {
		name: string;
		description: string;
		connection: string;
	};
	const picked = options.find((c) => c.id === chosen) ?? options[0];
	const connection = picked?.id ?? "";
	const none = free.isSuccess && options.length === 0;
	const notGraph = (connections.data ?? []).filter(
		(c) => c.category !== "graph-database",
	);
	const connectorOf = (kind: string) =>
		connectors.data?.find((c) => c.kind === kind);
	const titleOf = (kind: string) => connectorOf(kind)?.title ?? kind;
	const iconOf = (kind: string) => connectorIcon(kind, connectorOf(kind)?.icon);

	// The name comes from the connection until the person types their own.
	useEffect(() => {
		if (picked && !form.getValues("graph.name"))
			form.setValue("graph.name", picked.name.toLowerCase());
	}, [picked, form]);

	const fields: FieldConfig[] = [
		{
			name: "name",
			type: "text",
			label: "Name",
			description: "Lowercase; it is in every link to the Graph.",
			autoFocus: true,
		},
		{
			name: "description",
			type: "text",
			label: "Description",
			placeholder: "What this Graph is about",
			description: "Optional.",
		},
	];

	const submit = form.handleSubmit(() =>
		create.mutate(
			{
				name: name.trim(),
				description: description.trim(),
				connection_id: connection,
			},
			{ onSuccess: (graph) => navigate(modelPaths.global(graph.name)) },
		),
	);

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent className="max-w-[680px]">
				<Form {...form}>
					<form onSubmit={submit} className="grid gap-4">
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>New Graph</DialogTitle>
								<DialogDescription>
									A named home for models, Worlds and boards, over one graph
									database.
								</DialogDescription>
							</DialogHeader>
							{returned && picked?.id === returned && (
								<Alert tone="success" className="flex items-center gap-2 py-2">
									<Check className="size-4" />
									<span>
										Saved <b>{picked.name}</b> in Settings and chose it here.
										What you had typed is kept.
									</span>
								</Alert>
							)}
							<FormField.ObjectField
								control={form.control}
								name="graph"
								fields={fields}
								labelPosition="top"
								columns={2}
							/>
							{options.length > 0 && (
								<div className="grid gap-2">
									<span className="font-medium text-sm">Graph database</span>
									{options.map((c) => (
										<DatabaseCard
											key={c.id}
											connection={c}
											title={titleOf(c.kind)}
											icon={iconOf(c.kind)}
											checked={c.id === connection}
											fresh={c.id === returned}
											onSelect={() => form.setValue("graph.connection", c.id)}
										/>
									))}
									<p className="flex items-start gap-2 text-muted-foreground text-sm">
										The name comes from the connection; change it if you like.
										The Graph opens on its Global model, empty, ready for a
										first model.
									</p>
									<div className="flex items-center gap-3">
										<Button
											type="button"
											variant="ghost"
											size="sm"
											onClick={() =>
												route.addDatabase(name.trim(), description.trim())
											}
										>
											<Plus /> Add a database
										</Button>
										<span className="text-muted-foreground text-sm">
											another Neo4j, Memgraph, ArcadeDB, JanusGraph or
											TinkerGraph
										</span>
									</div>
								</div>
							)}
							{none && (
								<div className="grid gap-3">
									<EmptyState
										icon={<Database className="size-6" />}
										title="No graph database to hold a Graph"
										description={
											notGraph.length > 0
												? "A Graph is held by a graph database. Add one, or load this SQL data into one."
												: "A Graph is held by a graph database no other Graph uses. Add one."
										}
										actions={
											<Button
												type="button"
												size="sm"
												onClick={() =>
													route.addDatabase(name.trim(), description.trim())
												}
											>
												<Plus /> Add a database
											</Button>
										}
									/>
									{notGraph.length > 0 && (
										<div className="grid gap-1 rounded-control border p-3">
											<span className="font-medium text-muted-foreground text-xs uppercase">
												In this install, not graph databases
											</span>
											{notGraph.map((c) => (
												<div key={c.id} className="flex items-center gap-2">
													<BrandMark
														name={titleOf(c.kind)}
														src={iconOf(c.kind)}
														size="sm"
													/>
													<span className="font-medium">{c.name}</span>
													<span className="text-muted-foreground text-sm">
														{titleOf(c.kind)}
														{c.category ? ` · ${CATEGORIES[c.category]}` : ""}
													</span>
													<span className="ml-auto text-muted-foreground text-sm">
														can&apos;t hold a Graph
													</span>
												</div>
											))}
										</div>
									)}
								</div>
							)}
							{create.isError && <ProblemAlert error={create.error} />}
							<DialogFooter className="items-center sm:justify-between">
								<p className="max-w-[60%] text-muted-foreground text-sm">
									{none
										? "Add a database opens Settings › Add a connection on graph databases, and brings you back here with it chosen."
										: "Lists only graph databases no Graph holds yet: one connection serves one Graph. Admins and modellers create Graphs."}
								</p>
								<div className="flex gap-2">
									<Button type="button" variant="outline" onClick={onClose}>
										Cancel
									</Button>
									<Button
										type="submit"
										disabled={!name.trim() || !connection || create.isPending}
									>
										<Check /> Create Graph
									</Button>
								</div>
							</DialogFooter>
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
