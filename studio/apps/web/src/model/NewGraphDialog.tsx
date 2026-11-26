/**
 * New Graph: a modal over whatever page is open, for admins. It names a Graph
 * over a connection that serves none yet, then opens the Graph's global model.
 * Whether it is open lives in the URL (`?new-graph`), so Home's start row and
 * the header's "New Graph…" open the same modal:
 *
 *     const newGraph = useNewGraphRoute();
 *     newGraph.go();     // open it over the current page
 *     newGraph.close();
 *
 * `Shell` mounts `<NewGraphDialog />` once, beside Settings.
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
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useRole } from "@invana-studio/auth";
import { type FormEvent, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { useConnections } from "@/connections/queries";
import { modelPaths } from "./paths";
import { useCreateGraph, useGraphs } from "./queries";

export const NEW_GRAPH_PARAM = "new-graph";

export function useNewGraphRoute() {
	const [params] = useSearchParams();
	const navigate = useNavigate();
	const set = (open: boolean) => {
		const updated = new URLSearchParams(params);
		if (open) updated.set(NEW_GRAPH_PARAM, "");
		else updated.delete(NEW_GRAPH_PARAM);
		navigate({ search: updated.toString() });
	};
	return {
		open: params.has(NEW_GRAPH_PARAM),
		go: () => set(true),
		close: () => set(false),
	};
}

export function NewGraphDialog() {
	const { isAdmin } = useRole();
	const route = useNewGraphRoute();
	if (!isAdmin || !route.open) return null;
	return <NewGraphForm onClose={route.close} />;
}

function NewGraphForm({ onClose }: { onClose: () => void }) {
	const navigate = useNavigate();
	const connections = useConnections();
	const graphs = useGraphs();
	const create = useCreateGraph();
	const [name, setName] = useState("");
	const [connection, setConnection] = useState("");
	const taken = new Set((graphs.data ?? []).map((g) => g.connection_id));
	const free = (connections.data ?? []).filter((c) => !taken.has(c.id));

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
						{connections.isSuccess && free.length === 0 && (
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
