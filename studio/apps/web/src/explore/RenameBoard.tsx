/**
 * Rename a board, in a modal: its title, saved as it is typed once Rename is
 * pressed; a blank title cannot be saved.
 *
 *     <RenameBoard graph={graph} board={board} onClose={() => setRenaming(null)} />
 */

import {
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
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@invana/ui";
import { useProblemWords } from "@/app/Disconnected";
import type { BoardOut } from "./queries";
import { useRenameBoard } from "./queries";

export function RenameBoard({
	graph,
	board,
	onClose,
}: {
	graph: string;
	board: BoardOut;
	onClose: () => void;
}) {
	const words = useProblemWords();
	const rename = useRenameBoard(graph);
	const form = useForm<FieldValues>({
		defaultValues: { board: { title: board.title } },
	});
	const title = ((form.watch("board.title") as string) ?? "").trim();
	const submit = form.handleSubmit(() =>
		rename.mutate({ board: board.id, title }, { onSuccess: onClose }),
	);
	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent>
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>Rename board</DialogTitle>
							</DialogHeader>
							<FormField.ObjectField
								control={form.control}
								name="board"
								fields={[
									{
										name: "title",
										type: "text",
										label: "Title",
										autoFocus: true,
										colSpan: 2,
									},
								]}
								labelPosition="top"
								columns={2}
							/>
							{rename.error ? (
								<p role="alert" className="text-sm text-destructive">
									{words(rename.error)}
								</p>
							) : null}
							<DialogFooter>
								<Button type="button" variant="outline" onClick={onClose}>
									Cancel
								</Button>
								<Button
									type="submit"
									disabled={!title || title === board.title || rename.isPending}
								>
									Rename
								</Button>
							</DialogFooter>
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
