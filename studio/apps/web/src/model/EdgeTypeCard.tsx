/**
 * The card a selected edge type opens on a board, as `<ModellerApp card>`
 * parts (a form, so `md`): its name, the
 * relationship type in the database, its two ends and its properties. You
 * edit it into the draft (the first save starts one, as a node type's
 * first edit does), set its status and tags, or delete it from the draft. A
 * property opens in the same modal as a node type's.
 */

import type { ModellerCard } from "@invana/canvas-ui";
import {
	type FieldConfig,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import { dataVar } from "@invana/styling/color";
import { Badge, Button } from "@invana/ui";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { ProblemAlert } from "@/app/ProblemAlert";
import { AddToAssistant } from "@/assistant/AddToAssistant";
import { drawnVersion } from "./board";
import { describe } from "./describe";
import { PropertyDialog } from "./PropertyDialog";
import {
	type ModelInfo,
	type Property,
	type Status,
	useDraft,
} from "./queries";
import { StatusBadge, StatusMenu, TagChips, TagsPopover } from "./standing";

/** The card for edge type `edge` of `model`, or `null` when none is selected. Call it on every render. */
export function useEdgeTypeCard({
	graph,
	model,
	edge,
	onClose,
}: {
	graph: string;
	model: ModelInfo | undefined;
	/** The edge type's name. */
	edge: string | null;
	onClose: () => void;
}): ModellerCard | null {
	const version = model ? drawnVersion(model) : undefined;
	const found = edge
		? version?.edge_types.find((e) => e.name === edge)
		: undefined;
	const draft = useDraft(graph, model?.name ?? "");
	const formId = useId();
	const form = useForm<FieldValues>({
		defaultValues: { edge: { name: "", type: "", source: "", target: "" } },
	});
	const { name, type, source, target } = form.watch("edge") as Record<
		"name" | "type" | "source" | "target",
		string
	>;
	const [editing, setEditing] = useState<Property | null | undefined>();
	// A new edge type is a new card: the open property and the last error go.
	// biome-ignore lint/correctness/useExhaustiveDependencies: reset on the selection only
	useEffect(() => {
		setEditing(undefined);
		draft.reset();
	}, [model?.name, edge]);

	useEffect(() => {
		if (!found) return;
		form.reset({
			edge: {
				name: found.name,
				type: found.type,
				source: found.source,
				target: found.target,
			},
		});
	}, [found, form]);

	if (!model || !version || !found) return null;
	const nodeTypes = version.node_types.map((t) => t.name);
	const changed =
		name.trim() !== found.name ||
		type.trim() !== found.type ||
		source !== found.source ||
		target !== found.target;

	/** One change to the draft, starting the draft first when the model has none. */
	const change = async (body: {
		name?: string;
		type?: string;
		source?: string;
		target?: string;
		status?: Status;
		tags?: string[];
		properties?: Property[];
	}) => {
		if (!model.draft) await draft.mutateAsync({ op: "start" });
		await draft.mutateAsync({ op: "change-edge", key: found.key, body });
	};
	const save = form.handleSubmit(() => {
		void change({
			name: name.trim(),
			type: type.trim() || name.trim(),
			source,
			target,
		}).catch(() => undefined);
	});
	const remove = async () => {
		if (!model.draft) await draft.mutateAsync({ op: "start" });
		await draft.mutateAsync({ op: "remove-edge", key: found.key });
		onClose();
	};
	const saveProperty = (p: Property) => {
		const others = found.properties.filter(
			(x) => x.name !== (editing?.name ?? p.name),
		);
		const at = editing
			? found.properties.findIndex((x) => x.name === editing.name)
			: -1;
		const next = [...others];
		next.splice(at >= 0 ? at : next.length, 0, p);
		void change({ properties: next })
			.then(() => setEditing(undefined))
			.catch(() => undefined);
	};

	const ends = nodeTypes.map((t) => ({ label: t, value: t }));
	const fields: FieldConfig[] = [
		{ name: "name", type: "text", label: "Name" },
		{ name: "type", type: "text", label: "Type in DB" },
		{ name: "source", type: "select", label: "From", options: ends },
		{ name: "target", type: "select", label: "To", options: ends },
	];

	return {
		label: `${found.name}, selected`,
		size: "md",
		icon: (
			<span
				aria-hidden
				className="size-2.5 shrink-0 rounded-full"
				style={{ background: dataVar(model.hue) }}
			/>
		),
		title: (
			<span className="flex items-baseline gap-2">
				<span className="font-semibold">{found.name}</span>
				<span className="font-normal text-muted-foreground">
					{model.name} · edge type
				</span>
			</span>
		),
		aside: (
			<AddToAssistant
				icon
				chip={{
					kind: "edge type",
					ref: `${model.name}/${found.key}`,
					label: `${model.name}.${found.name}`,
				}}
			/>
		),
		body: (
			<>
				<Form {...form}>
					<form
						id={formId}
						onSubmit={save}
						aria-label={`Edit edge type ${found.name}`}
						className="flex flex-col gap-3"
					>
						<p className="text-muted-foreground">
							{model.draft
								? `In the ${model.name} v${model.draft} draft. Nothing changes until it is published.`
								: `v${model.active} is active; saving starts a draft.`}
						</p>
						<div className="flex flex-wrap items-center gap-1.5">
							<StatusBadge status={found.status} always />
							<TagChips tags={found.tags} />
							<span className="flex-1" />
							<StatusMenu
								status={found.status}
								onChange={(status) =>
									void change({ status }).catch(() => undefined)
								}
							/>
							<TagsPopover
								graph={graph}
								tags={found.tags}
								onChange={(tags) =>
									void change({ tags }).catch(() => undefined)
								}
							/>
						</div>
						<FormField.ObjectField
							control={form.control}
							name="edge"
							fields={fields}
							labelPosition="top"
							size="sm"
							columns={2}
						/>
						<section className="flex flex-col gap-1.5">
							<div className="flex items-center">
								<h3 className="flex-1 font-semibold text-muted-foreground text-xs tracking-wide">
									PROPERTIES · {found.properties.length}
								</h3>

								<Button
									type="button"
									variant="ghost"
									size="xs"
									onClick={() => setEditing(null)}
								>
									<Plus /> Add property
								</Button>
							</div>
							{found.properties.length === 0 && (
								<p className="text-muted-foreground">None yet.</p>
							)}
							<ul className="flex flex-col">
								{found.properties.map((p) => (
									<li
										key={p.name}
										className="flex h-control items-center gap-2 border-b last:border-b-0"
									>
										<span className="font-semibold">{p.name}</span>
										<Badge variant="outline">{p.range ?? "string"}</Badge>
										<span className="flex-1 truncate text-muted-foreground">
											{describe.flags(p)}
										</span>

										<Button
											type="button"
											variant="ghost"
											size="icon-xs"
											aria-label={`Edit ${p.name}`}
											onClick={() => setEditing(p)}
										>
											<Pencil />
										</Button>
										<Button
											type="button"
											variant="ghost"
											size="icon-xs"
											aria-label={`Remove ${p.name}`}
											onClick={() =>
												void change({
													properties: found.properties.filter(
														(x) => x.name !== p.name,
													),
												}).catch(() => undefined)
											}
										>
											<Trash2 />
										</Button>
									</li>
								))}
							</ul>
						</section>
						{draft.isError && editing === undefined && (
							<ProblemAlert error={draft.error} />
						)}
					</form>
				</Form>
				<PropertyDialog
					graph={graph}
					owner={found.name}
					initial={editing ?? null}
					taken={found.properties.map((x) => x.name)}
					open={editing !== undefined}
					onOpenChange={(o) => !o && setEditing(undefined)}
					onSave={saveProperty}
					pending={draft.isPending}
					error={draft.error}
				/>
			</>
		),
		footer: (
			<>
				<Button
					type="button"
					variant="ghost"
					size="sm"
					className="text-destructive"
					disabled={draft.isPending}
					onClick={() => void remove().catch(() => undefined)}
				>
					<Trash2 /> Delete from the draft
				</Button>
				<span className="flex-1" />
				<Button
					type="submit"
					form={formId}
					size="sm"
					disabled={!changed || !name.trim() || draft.isPending}
				>
					Save to draft
				</Button>
			</>
		),
		onClose,
	};
}
