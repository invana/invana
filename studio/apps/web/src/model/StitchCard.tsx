/**
 * The floating card a selected stitch opens on the global board: its kind,
 * its ends, what it joins on, and whether queries may cross it. The owner
 * switches crossing and removes it; Remove asks once before it goes. A
 * removed stitch stays listed in the tree, for history.
 */
import { type FieldValues, Form, FormField, useForm } from "@invana/forms";
import { Badge, Button, Card } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { AddToAssistant } from "@/assistant/AddToAssistant";
import { type StitchInfo, useStitch } from "./queries";

/** What a stitch joins on: `code = iata`, or its relationship type. */
export function joinsOn(s: StitchInfo): string {
	if (s.kind === "anchor")
		return `${s.from_property} = ${s.to_property}${s.match === "case_insensitive" ? " (any case)" : ""}`;
	return s.name === s.type ? (s.type ?? "") : `${s.name} (${s.type})`;
}

export function StitchCard({
	graph,
	stitch,
	onClose,
}: {
	graph: string;
	stitch: StitchInfo;
	onClose: () => void;
}) {
	const edit = useStitch(graph);
	const [removing, setRemoving] = useState(false);
	const removed = stitch.state === "removed";
	const form = useForm<FieldValues>({
		defaultValues: { stitch: { crossable: stitch.crossable } },
	});
	// What was saved is what the switch shows; a reset in code does not save again.
	useEffect(() => {
		form.reset({ stitch: { crossable: stitch.crossable } });
	}, [stitch.crossable, form]);
	return (
		<Card
			role="region"
			aria-label="Stitch, selected"
			className="absolute top-3 right-3 z-10 w-80 gap-0 p-0 shadow-lg"
		>
			<div className="flex h-control-lg items-center gap-2 border-b px-3">
				<span className="flex-1 truncate font-semibold">
					{stitch.from_type} → {stitch.to_type}
				</span>
				<Badge tone={removed ? "muted" : "info"}>
					{removed ? "removed" : `${stitch.kind} stitch`}
				</Badge>
				<AddToAssistant
					icon
					chip={{
						kind: "stitch",
						ref: stitch.id,
						label: `${stitch.from_model}.${stitch.from_type} → ${stitch.to_model}.${stitch.to_type}`,
					}}
				/>
				<Button
					variant="ghost"
					size="icon-xs"
					aria-label="Close"
					onClick={onClose}
				>
					<X />
				</Button>
			</div>
			<div className="flex flex-col gap-3 p-3 text-sm">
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
				{edit.error && (
					<p role="alert" className="text-destructive">
						{problemMessage(edit.error)}
					</p>
				)}
				{!removed && (
					<div className="flex items-center gap-2">
						{removing ? (
							<>
								<span className="flex-1 text-muted-foreground">
									Plans that cross it stop working.
								</span>
								<Button
									variant="outline"
									size="sm"
									onClick={() => setRemoving(false)}
								>
									Keep
								</Button>
								<Button
									variant="destructive"
									size="sm"
									disabled={edit.isPending}
									onClick={() =>
										edit.mutate(
											{ op: "delete", id: stitch.id },
											{ onSuccess: onClose },
										)
									}
								>
									Remove
								</Button>
							</>
						) : (
							<Button
								variant="outline"
								size="sm"
								onClick={() => setRemoving(true)}
							>
								<Trash2 /> Remove the stitch
							</Button>
						)}
					</div>
				)}
			</div>
		</Card>
	);
}
