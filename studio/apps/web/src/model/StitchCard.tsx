/**
 * The card a selected stitch opens on the global board, as `<ModellerApp card>`
 * parts: its kind, its ends, what it joins on, and whether queries may cross
 * it. The owner switches crossing and removes it; Remove asks once before it
 * goes. A removed stitch stays listed in the tree, for history.
 */

import type { ModellerCard } from "@invana/canvas-ui";
import { type FieldValues, Form, FormField, useForm } from "@invana/forms";
import { Badge, Button, ConfirmDelete } from "@invana/ui";
import { Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { ProblemAlert } from "@/app/ProblemAlert";
import { AddToAssistant } from "@/assistant/AddToAssistant";
import { type StitchInfo, useStitch } from "./queries";

/** What a stitch joins on: `code = iata`, or its relationship type. */
export function joinsOn(s: StitchInfo): string {
	if (s.kind === "anchor")
		return `${s.from_property} = ${s.to_property}${s.match === "case_insensitive" ? " (any case)" : ""}`;
	return s.name === s.type ? (s.type ?? "") : `${s.name} (${s.type})`;
}

/** The card for `stitch`, or `null` when none is selected. Call it on every render. */
export function useStitchCard({
	graph,
	stitch,
	onClose,
}: {
	graph: string;
	stitch: StitchInfo | undefined;
	onClose: () => void;
}): ModellerCard | null {
	const edit = useStitch(graph);
	const [removing, setRemoving] = useState(false);
	const form = useForm<FieldValues>({
		defaultValues: { stitch: { crossable: stitch?.crossable ?? false } },
	});
	// What was saved is what the switch shows; a reset in code does not save again.
	useEffect(() => {
		form.reset({ stitch: { crossable: stitch?.crossable ?? false } });
	}, [stitch?.crossable, form]);
	if (!stitch) return null;
	const removed = stitch.state === "removed";
	return {
		label: "Stitch, selected",
		title: (
			<span className="font-semibold">
				{stitch.from_type} → {stitch.to_type}
			</span>
		),
		aside: (
			<>
				<Badge tone={removed ? "muted" : "info"}>
					{removed ? "removed" : `${stitch.kind} stitch`}
				</Badge>
				<span className="flex-1" />
				<AddToAssistant
					icon
					chip={{
						kind: "stitch",
						ref: stitch.id,
						label: `${stitch.from_model}.${stitch.from_type} → ${stitch.to_model}.${stitch.to_type}`,
					}}
				/>
			</>
		),
		body: (
			<div className="flex flex-col gap-3">
				<dl className="grid grid-cols-[96px_1fr] gap-y-1.5">
					<dt className="text-muted-foreground">From</dt>
					<dd>
						{stitch.from_model}.{stitch.from_type}
					</dd>
					<dt className="text-muted-foreground">To</dt>
					<dd>
						{stitch.to_model}.{stitch.to_type}
					</dd>
					<dt className="text-muted-foreground">Joins on</dt>
					<dd className="font-mono">{joinsOn(stitch)}</dd>
				</dl>
				<Form {...form}>
					<FormField.ObjectField
						control={form.control}
						name="stitch"
						fields={[
							{
								name: "crossable",
								type: "boolean",
								control: "switch",
								label: "Queries may cross it",
								disabled: removed || edit.isPending,
							},
						]}
						labelPosition="top"
						columns={1}
						onFieldChange={(_name, on) =>
							edit.mutate({
								op: "change",
								id: stitch.id,
								body: { crossable: on === true },
							})
						}
					/>
				</Form>
				{edit.error && <ProblemAlert error={edit.error} />}
				<ConfirmDelete
					open={removing}
					onOpenChange={(open) => {
						setRemoving(open);
						if (!open) edit.reset();
					}}
					title="Remove the stitch?"
					description="Plans that cross it stop working. It stays listed as removed."
					label="Remove"
					pending={edit.isPending}
					error={edit.error ? <ProblemAlert error={edit.error} /> : undefined}
					onConfirm={() =>
						edit.mutate(
							{ op: "delete", id: stitch.id },
							{
								onSuccess: () => {
									setRemoving(false);
									onClose();
								},
							},
						)
					}
				/>
			</div>
		),
		...(removed
			? {}
			: {
					footer: (
						<Button variant="ghost" size="sm" onClick={() => setRemoving(true)}>
							<Trash2 /> Remove the stitch
						</Button>
					),
				}),
		onClose,
	};
}
