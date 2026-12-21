/**
 * Undo load, asked first: what Undo would do, read against the graph now, then
 * the undo load, which opens. Loads' rows and a load's page both ask here.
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
} from "@invana/ui";
import { useNavigate } from "react-router";
import { ProblemAlert } from "@/app/ProblemAlert";
import { modelPaths } from "@/model/paths";
import { type LoadView, useUndo, useUndoPreview } from "./queries";

export function UndoDialog({
	graph,
	load,
	onClose,
}: {
	graph: string;
	/** The load to undo; the dialog is open while it is set. */
	load: LoadView | null;
	onClose: () => void;
}) {
	const navigate = useNavigate();
	const would = useUndoPreview(graph, load?.id ?? "", !!load);
	const undo = useUndo(graph);
	return (
		<AlertDialog
			open={!!load}
			onOpenChange={(open) => {
				if (open) return;
				undo.reset();
				onClose();
			}}
		>
			<AlertDialogContent>
				<AlertDialogHeader>
					<AlertDialogTitle>Undo {load?.source}?</AlertDialogTitle>
					<AlertDialogDescription>
						{would.data
							? `${would.data.removed.toLocaleString()} records are removed and ${would.data.restored.toLocaleString()} values put back; ${would.data.kept.toLocaleString()} changed since are kept.`
							: "What it wrote is removed or put back, unless it changed since."}{" "}
						The undo is a load of its own, and cannot itself be undone.
					</AlertDialogDescription>
				</AlertDialogHeader>
				{undo.error && <ProblemAlert error={undo.error} />}
				<AlertDialogFooter>
					<AlertDialogCancel>Keep it</AlertDialogCancel>
					<AlertDialogAction
						disabled={undo.isPending || !load}
						onClick={(event) => {
							event.preventDefault();
							if (!load) return;
							undo.mutate(load.id, {
								onSuccess: (undoing) => {
									onClose();
									navigate(modelPaths.load(graph, undoing.id));
								},
							});
						}}
					>
						Undo load
					</AlertDialogAction>
				</AlertDialogFooter>
			</AlertDialogContent>
		</AlertDialog>
	);
}
