/**
 * Model › Graphs: every Graph, each over one connection. Opening one opens its
 * global model; admins create one over a connection that serves none yet.
 */
import { Input, Label } from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	EmptyState,
	Spinner,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useAuth } from "@invana-studio/auth";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useConnections } from "@/connections/queries";
import { modelPaths } from "./paths";
import { useCreateGraph, useGraphs } from "./queries";

function NewGraphDialog({
	open,
	onOpenChange,
	taken,
}: {
	open: boolean;
	onOpenChange: (open: boolean) => void;
	taken: Set<string>;
}) {
	const navigate = useNavigate();
	const connections = useConnections();
	const create = useCreateGraph();
	const [name, setName] = useState("");
	const [connection, setConnection] = useState("");
	const free = (connections.data ?? []).filter((c) => !taken.has(c.id));

	const submit = (event: FormEvent) => {
		event.preventDefault();
		create.mutate(
			{ name: name.trim(), connection_id: connection },
			{
				onSuccess: (graph) => {
					onOpenChange(false);
					navigate(modelPaths.global(graph.name));
				},
			},
		);
	};

	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent>
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>New Graph</DialogTitle>
						<DialogDescription>
							A Graph is the scope its models describe: one connection, named.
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
						<legend className="pb-1.5 text-sm">Connection</legend>
						{free.length === 0 && (
							<p className="text-muted-foreground text-sm">
								Every connection already serves a Graph. Add one in Settings ›
								Connections.
							</p>
						)}
						{free.map((c) => (
							<label
								key={c.id}
								className="flex cursor-pointer items-center gap-3 rounded-control border p-2.5 has-[:checked]:border-primary has-[:checked]:bg-secondary"
							>
								<input
									type="radio"
									name="connection"
									checked={connection === c.id}
									onChange={() => setConnection(c.id)}
									className="accent-primary"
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
						<Button
							type="button"
							variant="outline"
							onClick={() => onOpenChange(false)}
						>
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

export function GraphsPage() {
	const { user } = useAuth();
	const admin = user?.role === "admin";
	const graphs = useGraphs();
	const [adding, setAdding] = useState(false);
	const taken = new Set((graphs.data ?? []).map((g) => g.connection_id));

	if (graphs.isPending)
		return (
			<div className="flex justify-center p-8">
				<Spinner />
			</div>
		);
	if (graphs.isError)
		return (
			<p role="alert" className="p-6 text-destructive">
				{problemMessage(graphs.error)}
			</p>
		);

	return (
		<div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-6">
			<div className="flex items-center gap-3">
				<h1 className="flex-1 text-heading">Graphs</h1>
				{admin && <Button onClick={() => setAdding(true)}>New Graph</Button>}
			</div>
			{graphs.data.length === 0 ? (
				<EmptyState
					title="No Graphs yet"
					description={
						admin
							? "Name a Graph over a connection, then describe it with models."
							: "Ask an admin to create one."
					}
					actions={
						admin && <Button onClick={() => setAdding(true)}>New Graph</Button>
					}
				/>
			) : (
				<ul className="flex flex-col divide-y rounded-control border bg-card">
					{graphs.data.map((g) => (
						<li key={g.id}>
							<Link
								to={modelPaths.global(g.name)}
								className="flex items-center gap-3 p-3 hover:bg-accent"
							>
								<span className="flex-1 font-semibold">{g.name}</span>
								<span className="text-muted-foreground text-sm">
									{g.connection_name} · {g.connection_kind} · {g.models}{" "}
									{g.models === 1 ? "model" : "models"}
								</span>
							</Link>
						</li>
					))}
				</ul>
			)}
			<NewGraphDialog open={adding} onOpenChange={setAdding} taken={taken} />
		</div>
	);
}
