/** Add a node type or an edge type to a model's draft. */
import {
	Input,
	Label,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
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
import { type FormEvent, useEffect, useState } from "react";
import { type ModelInfo, newProperty, useDraft } from "./queries";

interface Props {
	graph: string;
	model: ModelInfo;
	open: boolean;
	onOpenChange: (open: boolean) => void;
}

function Shell({
	title,
	open,
	onOpenChange,
	onSubmit,
	ready,
	pending,
	error,
	children,
}: {
	title: string;
	open: boolean;
	onOpenChange: (open: boolean) => void;
	onSubmit: () => void;
	ready: boolean;
	pending: boolean;
	error: unknown;
	children: React.ReactNode;
}) {
	const submit = (event: FormEvent) => {
		event.preventDefault();
		onSubmit();
	};
	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent>
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>{title}</DialogTitle>
						<DialogDescription>
							Added to the draft; nothing changes until it is published.
						</DialogDescription>
					</DialogHeader>
					{children}
					{error ? (
						<p role="alert" className="text-destructive text-sm">
							{problemMessage(error)}
						</p>
					) : null}
					<DialogFooter>
						<Button
							type="button"
							variant="outline"
							onClick={() => onOpenChange(false)}
						>
							Cancel
						</Button>
						<Button type="submit" disabled={!ready || pending}>
							Add to draft
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}

export function NodeTypeDialog({ graph, model, open, onOpenChange }: Props) {
	const draft = useDraft(graph, model.name);
	const [name, setName] = useState("");
	const [label, setLabel] = useState("");
	useEffect(() => {
		if (open) {
			setName("");
			setLabel("");
		}
	}, [open]);
	return (
		<Shell
			title={`New node type in ${model.name}`}
			open={open}
			onOpenChange={onOpenChange}
			ready={name.trim() !== ""}
			pending={draft.isPending}
			error={draft.error}
			onSubmit={() =>
				draft.mutate(
					{
						op: "add-node",
						body: {
							name: name.trim(),
							label: label.trim() || null,
							description: "",
							abstract: false,
							properties: [
								newProperty({ name: "id", key: true, required: true }),
							],
						},
					},
					{ onSuccess: () => onOpenChange(false) },
				)
			}
		>
			<div className="grid gap-1.5">
				<Label htmlFor="node-name">Name</Label>
				<Input
					id="node-name"
					value={name}
					onChange={(e) => setName(e.target.value)}
					autoFocus
				/>
			</div>
			<div className="grid gap-1.5">
				<Label htmlFor="node-label">Label in DB</Label>
				<Input
					id="node-label"
					value={label}
					placeholder={name || "same as name"}
					onChange={(e) => setLabel(e.target.value)}
				/>
			</div>
			<p className="text-muted-foreground text-sm">
				It starts with an <code>id</code> key; change it on the type's page.
			</p>
		</Shell>
	);
}

export function EdgeTypeDialog({ graph, model, open, onOpenChange }: Props) {
	const draft = useDraft(graph, model.name);
	const nodes = model.draft_version?.node_types ?? [];
	const [name, setName] = useState("");
	const [type, setType] = useState("");
	const [source, setSource] = useState("");
	const [target, setTarget] = useState("");
	useEffect(() => {
		if (open) {
			setName("");
			setType("");
			setSource("");
			setTarget("");
		}
	}, [open]);

	const end = (
		id: string,
		label: string,
		value: string,
		set: (v: string) => void,
	) => (
		<div className="grid gap-1.5">
			<Label htmlFor={id}>{label}</Label>
			<Select value={value} onValueChange={set}>
				<SelectTrigger id={id}>
					<SelectValue placeholder="Pick a node type" />
				</SelectTrigger>
				<SelectContent>
					{nodes.map((n) => (
						<SelectItem key={n.key} value={n.name}>
							{n.name}
						</SelectItem>
					))}
				</SelectContent>
			</Select>
		</div>
	);

	return (
		<Shell
			title={`New edge type in ${model.name}`}
			open={open}
			onOpenChange={onOpenChange}
			ready={name.trim() !== "" && source !== "" && target !== ""}
			pending={draft.isPending}
			error={draft.error}
			onSubmit={() =>
				draft.mutate(
					{
						op: "add-edge",
						body: {
							name: name.trim(),
							type: type.trim() || null,
							source,
							target,
							description: "",
							properties: [],
						},
					},
					{ onSuccess: () => onOpenChange(false) },
				)
			}
		>
			<div className="grid grid-cols-2 gap-3">
				<div className="grid gap-1.5">
					<Label htmlFor="edge-name">Name</Label>
					<Input
						id="edge-name"
						value={name}
						onChange={(e) => setName(e.target.value)}
						autoFocus
					/>
				</div>
				<div className="grid gap-1.5">
					<Label htmlFor="edge-type">Type in DB</Label>
					<Input
						id="edge-type"
						value={type}
						placeholder={name || "same as name"}
						onChange={(e) => setType(e.target.value)}
					/>
				</div>
				{end("edge-source", "From", source, setSource)}
				{end("edge-target", "To", target, setTarget)}
			</div>
		</Shell>
	);
}
