/**
 * What Fix values and Add by hand share: the typed rows sent as a draft load,
 * its preview (every count the engine's), the write, and the wait until it
 * settles. A draft left behind by Back or Close is discarded.
 *
 *     const steps = useHandSteps(graph, "fix");
 *     steps.check({ model, type, rows, note });   // a draft, then its preview
 *     steps.write();                               // runs it; `settled` once done
 */
import {
	MetricGrid,
	MetricTile,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { useEffect, useState } from "react";
import {
	discardLoad,
	type HandRow,
	type LoadPreview,
	type LoadView,
	useHandLoad,
	useLoad,
	usePreviewLoad,
	useRunLoad,
} from "./queries";

export function useHandSteps(graph: string, how: "fix" | "add") {
	const make = useHandLoad(graph, how);
	const check = usePreviewLoad(graph);
	const run = useRunLoad(graph);
	const [draft, setDraft] = useState<LoadView | null>(null);
	const [preview, setPreview] = useState<LoadPreview | null>(null);
	const [writing, setWriting] = useState<string | null>(null);

	const discard = () => {
		if (draft && !writing) void discardLoad(graph, draft.id);
		setDraft(null);
		setPreview(null);
	};
	return {
		draft,
		preview,
		writing,
		busy: make.isPending || check.isPending || run.isPending || !!writing,
		error: make.error ?? check.error ?? run.error,
		/** Send the rows as a draft and preview it; nothing is written. */
		check: (input: {
			model: string;
			type: string;
			rows: HandRow[];
			note?: string;
		}) =>
			make.mutate(input, {
				onSuccess: (made) => {
					setDraft(made);
					check.mutate(made.id, { onSuccess: setPreview });
				},
			}),
		/** Run the previewed draft; `writing` holds its id until it settles. */
		write: () =>
			draft &&
			run.mutate(draft.id, { onSuccess: (running) => setWriting(running.id) }),
		/** Back to editing: the draft is dropped, as the next preview makes a new one. */
		discard,
	};
}

/** Waits for a running load to settle, then calls `onSettled` with it. */
export function Settling({
	graph,
	id,
	onSettled,
}: {
	graph: string;
	id: string;
	onSettled: (load: LoadView) => void;
}) {
	const load = useLoad(graph, id).data;
	useEffect(() => {
		if (load && load.state !== "running") onSettled(load);
	}, [load, onSettled]);
	return <span className="text-muted-foreground text-sm">Writing…</span>;
}

/** A fix's preview: the engine's counts, then each refused record and why. */
export function HandPreview({
	preview,
	fixedCaption,
}: {
	preview: LoadPreview;
	/** What the Records fixed tile says under its number: `BER, matched by code`. */
	fixedCaption: string;
}) {
	return (
		<div className="flex flex-col gap-3">
			<MetricGrid columns={3}>
				<MetricTile
					label="Records fixed"
					value={preview.updated.toLocaleString()}
					caption={fixedCaption}
				/>
				<MetricTile
					label="Values changed"
					value={preview.values_changed.toLocaleString()}
					caption="the rest already hold them"
				/>
				<MetricTile
					label="Refused"
					value={preview.refused.toLocaleString()}
					caption={
						preview.refused ? "kept out, a reason each" : "nothing kept out"
					}
					tone={preview.refused ? "warning" : undefined}
					flagged={preview.refused > 0}
				/>
			</MetricGrid>
			{preview.refusals.length > 0 && (
				<Table>
					<TableHeader>
						<TableRow>
							<TableHead>Record</TableHead>
							<TableHead>Why it is refused</TableHead>
						</TableRow>
					</TableHeader>
					<TableBody>
						{preview.refusals.map((r) => (
							<TableRow key={`${r.row}:${r.code}:${r.property ?? ""}`}>
								<TableCell className="font-mono font-semibold">
									{r.record_key ?? "—"}
								</TableCell>
								<TableCell>
									<span className="inline-flex items-center gap-1.5">
										<StatusDot tone="warning" size="xs" />
										{r.message}
									</span>
								</TableCell>
							</TableRow>
						))}
					</TableBody>
				</Table>
			)}
		</div>
	);
}
