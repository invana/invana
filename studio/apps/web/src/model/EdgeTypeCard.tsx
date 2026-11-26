/**
 * The floating card a selected edge type opens on a board: its name, the
 * relationship type in the database, its two ends and its properties. Modellers
 * and admins edit it into the draft (the first save starts one, as a node type's
 * first edit does) or delete it from the draft; everyone else reads it. A
 * property opens in the same modal as a node type's.
 */

import {
	Input,
	Label,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import { dataVar } from "@invana/styling/color";
import { Badge, Button, Card } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Pencil, Plus, Trash2, X } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { AddToAssistant } from "@/assistant/AddToAssistant";
import { drawnVersion, hueOf } from "./board";
import { describe } from "./describe";
import { PropertyDialog } from "./PropertyDialog";
import { type ModelInfo, type Property, useDraft } from "./queries";

export function EdgeTypeCard({
	graph,
	model,
	edge,
	canModel,
	onClose,
}: {
	graph: string;
	model: ModelInfo;
	/** The edge type's name. */
	edge: string;
	canModel: boolean;
	onClose: () => void;
}) {
	const version = drawnVersion(model);
	const found = version?.edge_types.find((e) => e.name === edge);
	const draft = useDraft(graph, model.name);
	const [name, setName] = useState("");
	const [type, setType] = useState("");
	const [source, setSource] = useState("");
	const [target, setTarget] = useState("");
	const [editing, setEditing] = useState<Property | null | undefined>();

	useEffect(() => {
		if (!found) return;
		setName(found.name);
		setType(found.type);
		setSource(found.source);
		setTarget(found.target);
	}, [found]);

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
		properties?: Property[];
	}) => {
		if (!model.draft) await draft.mutateAsync({ op: "start" });
		await draft.mutateAsync({ op: "change-edge", key: found.key, body });
	};
	const save = (event: FormEvent) => {
		event.preventDefault();
		void change({
			name: name.trim(),
			type: type.trim() || name.trim(),
			source,
			target,
		}).catch(() => undefined);
	};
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

	const end = (
		id: string,
		label: string,
		value: string,
		onChange: (v: string) => void,
	) => (
		<div className="grid gap-1.5">
			<Label htmlFor={id}>{label}</Label>
			<Select value={value} onValueChange={onChange} disabled={!canModel}>
				<SelectTrigger id={id}>
					<SelectValue />
				</SelectTrigger>
				<SelectContent>
					{nodeTypes.map((t) => (
						<SelectItem key={t} value={t}>
							{t}
						</SelectItem>
					))}
				</SelectContent>
			</Select>
		</div>
	);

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
			<form
				onSubmit={save}
				aria-label={`Edit edge type ${found.name}`}
				className="flex flex-col gap-3 p-3 text-sm"
			>
				<p className="text-muted-foreground">
					{model.draft
						? `In the ${model.name} v${model.draft} draft. Nothing changes until it is published.`
						: canModel
							? `v${model.active} is active; saving starts a draft.`
							: `In ${model.name} v${model.active}.`}
				</p>
				<div className="grid grid-cols-2 gap-2.5">
					<div className="grid gap-1.5">
						<Label htmlFor="edge-card-name">Name</Label>
						<Input
							id="edge-card-name"
							value={name}
							readOnly={!canModel}
							onChange={(e) => setName(e.target.value)}
						/>
					</div>
					<div className="grid gap-1.5">
						<Label htmlFor="edge-card-type">Type in DB</Label>
						<Input
							id="edge-card-type"
							className="font-mono"
							value={type}
							readOnly={!canModel}
							onChange={(e) => setType(e.target.value)}
						/>
					</div>
					{end("edge-card-source", "From", source, setSource)}
					{end("edge-card-target", "To", target, setTarget)}
				</div>
				<section className="flex flex-col gap-1.5">
					<div className="flex items-center">
						<h3 className="flex-1 font-semibold text-muted-foreground text-xs tracking-wide">
							PROPERTIES · {found.properties.length}
						</h3>
						{canModel && (
							<Button
								type="button"
								variant="ghost"
								size="xs"
								onClick={() => setEditing(null)}
							>
								<Plus /> Add property
							</Button>
						)}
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
								{canModel && (
									<>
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
									</>
								)}
							</li>
						))}
					</ul>
				</section>
				{draft.isError && editing === undefined && (
					<p role="alert" className="text-destructive">
						{problemMessage(draft.error)}
					</p>
				)}
				{canModel && (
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
				)}
			</form>
			<PropertyDialog
				owner={found.name}
				initial={editing ?? null}
				open={editing !== undefined}
				onOpenChange={(o) => !o && setEditing(undefined)}
				onSave={saveProperty}
				pending={draft.isPending}
				error={draft.isError ? problemMessage(draft.error) : null}
			/>
		</Card>
	);
}
