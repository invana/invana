/**
 * The floating card a selected edge type opens on a board: its name, the
 * relationship type in the database, its two ends and its properties. You
 * edit it into the draft (the first save starts one, as a node type's
 * first edit does), set its status and tags, or delete it from the draft. A
 * property opens in the same modal as a node type's.
 */

import {
	type FieldConfig,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import { dataVar } from "@invana/styling/color";
import { Badge, Button, Card } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Pencil, Plus, Trash2, X } from "lucide-react";
import { useEffect, useState } from "react";
import { AddToAssistant } from "@/assistant/AddToAssistant";
import { drawnVersion, hueOf } from "./board";
import { describe } from "./describe";
import { PropertyDialog } from "./PropertyDialog";
import {
	type ModelInfo,
	type Property,
	type Status,
	useDraft,
} from "./queries";
import { StatusBadge, StatusMenu, TagChips, TagsPopover } from "./standing";

export function EdgeTypeCard({
	graph,
	model,
	edge,
	onClose,
}: {
	graph: string;
	model: ModelInfo;
	/** The edge type's name. */
	edge: string;
	onClose: () => void;
}) {
	const version = drawnVersion(model);
	const found = version?.edge_types.find((e) => e.name === edge);
	const draft = useDraft(graph, model.name);
	const form = useForm<FieldValues>({
		defaultValues: { edge: { name: "", type: "", source: "", target: "" } },
	});
	const { name, type, source, target } = form.watch("edge") as Record<
		"name" | "type" | "source" | "target",
		string
	>;
	const [editing, setEditing] = useState<Property | null | undefined>();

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

	if (!version || !found) return null;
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

	return (
		<Card
			role="region"
			aria-label={`${found.name}, selected`}
			className="absolute top-3 right-3 z-10 w-96 gap-0 p-0 shadow-lg"
		>
			<div className="flex h-control-lg items-center gap-2 border-b px-3">
				<span
					aria-hidden
					className="size-2.5 rounded-full"
					style={{ background: dataVar(hueOf(model.name)) }}
				/>
				<span className="font-semibold">{found.name}</span>
				<span className="flex-1 truncate text-muted-foreground text-sm">
					{model.name} · edge type
				</span>
				<AddToAssistant
					icon
					chip={{
						kind: "edge type",
						ref: `${model.name}/${found.key}`,
						label: `${model.name}.${found.name}`,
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
			<Form {...form}>
				<form
					onSubmit={save}
					aria-label={`Edit edge type ${found.name}`}
					className="flex flex-col gap-3 p-3 text-sm"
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
							onChange={(tags) => void change({ tags }).catch(() => undefined)}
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
						<p role="alert" className="text-destructive">
							{problemMessage(draft.error)}
						</p>
					)}

					<div className="flex gap-2">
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
							size="sm"
							disabled={!changed || !name.trim() || draft.isPending}
						>
							Save to draft
						</Button>
					</div>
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
				error={draft.isError ? problemMessage(draft.error) : null}
			/>
		</Card>
	);
}
