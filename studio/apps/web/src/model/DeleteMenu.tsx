/**
 * The ⋯ menu on a Graph's or a model's page header and a World's card,
 * Delete its last item.
 * Delete opens the kit's `ConfirmDelete` over the engine's delete-impact:
 * what goes with it, what blocks it (each blocker a link to where it is let
 * go), and for a Graph or a model the name to type. A refused delete (`delete_blocked`) keeps the
 * dialog open with the engine's detail. Studio formats the impact; it counts
 * nothing.
 *
 * | Prop | Does |
 * |---|---|
 * | `graph` | the Graph |
 * | `target` | the Graph, one of its models or one of its Worlds |
 * | `onDeleted` | where to go once it is gone |
 */

import {
	Button,
	ConfirmDelete,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from "@invana/ui";
import { MoreHorizontal } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useNavigate } from "react-router";
import { ProblemAlert } from "@/app/ProblemAlert";
import { explorePaths } from "@/explore/paths";
import { modelPaths } from "./paths";
import {
	type DeleteImpact,
	type DeleteTarget,
	useDeleteImpact,
	useDeleteTarget,
} from "./queries";

const KIND: Record<string, [string, string]> = {
	model: ["Model", "Models"],
	version: ["Version", "Versions"],
	stitch: ["Stitch", "Stitches"],
	world: ["World", "Worlds"],
	guardrail: ["Guardrail", "Guardrails"],
	board: ["Board", "Boards"],
	load: ["Load", "Loads"],
	assistant_session: ["Assistant session", "Assistant sessions"],
};

const kindName = (kind: string, n: number) =>
	(KIND[kind] ?? [kind, kind])[n === 1 ? 0 : 1];

/** Where a blocker is let go, and what the link says. */
function letGo(
	graph: string,
	model: string | undefined,
	b: DeleteImpact["blocked_by"][number],
): { to?: string; fix: string } {
	if (b.kind === "world")
		return {
			to: modelPaths.world(graph, b.name),
			fix: model ? `Remove ${model} from it` : "Open",
		};
	if (b.kind === "board")
		return {
			to: explorePaths.board(graph, String(b.id)),
			fix: "Open the board",
		};
	return { fix: "Open" };
}

const WHAT = { graph: "Graph", model: "model", world: "World" } as const;

export function DeleteMenu({
	graph,
	target,
	onDeleted,
}: {
	graph: string;
	target: DeleteTarget;
	onDeleted: () => void;
}) {
	const [open, setOpen] = useState(false);
	const navigate = useNavigate();
	const impact = useDeleteImpact(graph, target, open);
	const remove = useDeleteTarget(graph, target);
	const name = target.kind === "graph" ? graph : target.name;
	const what = WHAT[target.kind];
	const model = target.kind === "model" ? target.name : undefined;

	const close = (next: boolean) => {
		setOpen(next);
		if (!next) remove.reset();
	};
	const description: ReactNode = impact.isPending ? (
		"Reading what goes with it…"
	) : impact.isError ? (
		<ProblemAlert error={impact.error} />
	) : undefined;

	return (
		<>
			<DropdownMenu>
				<DropdownMenuTrigger asChild>
					<Button
						variant={
							target.kind === "world" || target.kind === "graph"
								? "ghost"
								: "outline"
						}
						size={target.kind === "world" ? "icon-xs" : "icon-sm"}
						aria-label={`Actions for ${name}`}
					>
						<MoreHorizontal />
					</Button>
				</DropdownMenuTrigger>
				<DropdownMenuContent align="end">
					<DropdownMenuItem
						className="text-destructive focus:text-destructive"
						onSelect={() => setOpen(true)}
					>
						Delete {what}
					</DropdownMenuItem>
				</DropdownMenuContent>
			</DropdownMenu>
			<ConfirmDelete
				open={open}
				onOpenChange={close}
				title={`Delete ${what} ${name}?`}
				description={description}
				goesWith={impact.data?.goes_with.map((g) => ({
					kind: kindName(g.kind, g.count),
					count: g.count.toLocaleString(),
					names: [
						...g.names,
						...(g.count > g.names.length
							? [`+${g.count - g.names.length}`]
							: []),
					].join(" · "),
				}))}
				blockedBy={impact.data?.blocked_by.map((b) => {
					const { to, fix } = letGo(graph, model, b);
					return {
						key: `${b.kind}:${b.id}`,
						name: b.name,
						kind: kindName(b.kind, 1),
						fix,
						onSelect: to
							? () => {
									setOpen(false);
									navigate(to);
								}
							: undefined,
					};
				})}
				keep={
					target.kind === "graph"
						? "The data in the database is not touched."
						: undefined
				}
				confirmName={target.kind === "world" ? undefined : name}
				pending={remove.isPending || impact.isPending}
				error={remove.error ? <ProblemAlert error={remove.error} /> : undefined}
				onConfirm={() =>
					remove.mutate(undefined, {
						onSuccess: () => {
							setOpen(false);
							onDeleted();
						},
						onError: () => void impact.refetch(),
					})
				}
			/>
		</>
	);
}
