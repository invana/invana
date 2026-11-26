/**
 * A node type: what it maps to, the ontology class it came from, its parent
 * and whether it is abstract (`TypeKind`), its own properties, then what it
 * inherits. In a draft, modellers and admins add a property or open one in a
 * modal to edit it; the draft banner says what is staged and leads to
 * publishing.
 */

import { Input, Label } from "@invana/forms";
import { dataVar } from "@invana/styling/color";
import {
	Badge,
	Button,
	Dialog,
	DialogContent,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	Spinner,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useRole } from "@invana-studio/auth";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link, useParams } from "react-router";
import { AddToAssistant } from "@/assistant/AddToAssistant";
import { drawnVersion, hueOf } from "./board";
import { describe } from "./describe";
import { PropertyDialog } from "./PropertyDialog";
import { PublishDialog } from "./PublishDialog";
import { modelPaths } from "./paths";
import { type Property, useDraft, useDraftCheck, useModel } from "./queries";
import { InheritedProperties, TypeGeo, TypeKind } from "./TypeKind";

function RenameDialog({
	open,
	onOpenChange,
	name,
	label,
	onSave,
}: {
	open: boolean;
	onOpenChange: (open: boolean) => void;
	name: string;
	label: string;
	onSave: (name: string, label: string) => void;
}) {
	const [n, setN] = useState(name);
	const [l, setL] = useState(label);
	useEffect(() => {
		if (open) {
			setN(name);
			setL(label);
		}
	}, [open, name, label]);
	const submit = (event: FormEvent) => {
		event.preventDefault();
		onSave(n.trim(), l.trim());
	};
	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent>
				<form onSubmit={submit} className="flex flex-col gap-4">
					<DialogHeader>
						<DialogTitle>Rename {name}</DialogTitle>
					</DialogHeader>
					<div className="grid gap-1.5">
						<Label htmlFor="type-name">Name</Label>
						<Input
							id="type-name"
							value={n}
							onChange={(e) => setN(e.target.value)}
							autoFocus
						/>
					</div>
					<div className="grid gap-1.5">
						<Label htmlFor="type-label">Label in DB</Label>
						<Input
							id="type-label"
							value={l}
							onChange={(e) => setL(e.target.value)}
						/>
					</div>
					<DialogFooter>
						<Button
							type="button"
							variant="outline"
							onClick={() => onOpenChange(false)}
						>
							Cancel
						</Button>
						<Button type="submit" disabled={!n.trim()}>
							Save to draft
						</Button>
					</DialogFooter>
				</form>
			</DialogContent>
		</Dialog>
	);
}

export function TypePage() {
	const { graph = "", model: modelName = "", type: key = "" } = useParams();
	const { canModel } = useRole();
	const model = useModel(graph, modelName);
	const draft = useDraft(graph, modelName);
	const check = useDraftCheck(
		graph,
		modelName,
		canModel && Boolean(model.data?.draft),
	);
	const [editing, setEditing] = useState<Property | null | undefined>(
		undefined,
	);
	const [renaming, setRenaming] = useState(false);
	const [publishing, setPublishing] = useState(false);

	if (model.isPending)
		return (
			<div className="flex h-full items-center justify-center">
				<Spinner />
			</div>
		);
	if (model.isError)
		return (
			<p role="alert" className="p-6 text-destructive">
				{problemMessage(model.error)}
			</p>
		);
	const m = model.data;
	const node = drawnVersion(m)?.node_types.find((t) => t.key === key);
	if (!node)
		return (
			<p className="p-6 text-muted-foreground">
				This model has no such node type.
			</p>
		);
	const editable = canModel && m.draft !== null;
	const staged = check.data?.staged ?? [];
	const stagedOn = (property: string) =>
		staged.find((c) => c.where === `${node.name}.${property}`);

	const save = (properties: Property[]) =>
		draft.mutate(
			{ op: "change-node", key: node.key, body: { properties } },
			{ onSuccess: () => setEditing(undefined) },
		);
	const saveProperty = (p: Property) => {
		const others = node.properties.filter(
			(x) => x.name !== (editing?.name ?? p.name),
		);
		const at = editing
			? node.properties.findIndex((x) => x.name === editing.name)
			: -1;
		const next = [...others];
		next.splice(at >= 0 ? at : next.length, 0, p);
		save(next);
	};

	return (
		<div className="flex h-full flex-col overflow-auto">
			{m.draft && (
				<div className="flex h-control-lg shrink-0 items-center gap-2.5 border-b bg-secondary px-6 text-sm">
					<StatusDot tone="warning" />
					<span>
						Editing{" "}
						<b>
							{m.name} v{m.draft} draft
						</b>
						.{m.active ? ` v${m.active} stays active until you publish.` : ""}
					</span>
					<span className="flex-1" />
					<span className="text-muted-foreground">
						{m.staged} staged ·{" "}
						{check.data?.issues.length
							? `${check.data.issues.length} to fix`
							: "valid"}
					</span>
					{canModel && (
						<Button size="xs" onClick={() => setPublishing(true)}>
							Review and publish
						</Button>
					)}
				</div>
			)}
			<div className="flex flex-col gap-4 p-6">
				<div className="flex flex-wrap items-center gap-2.5">
					<span
						aria-hidden
						className="size-3 rounded-full"
						style={{ background: dataVar(hueOf(m.name)) }}
					/>
					<h1 className="text-heading">{node.name}</h1>
					<Badge variant="outline">node type</Badge>
					<span className="text-muted-foreground text-sm">
						{node.abstract ? (
							"abstract"
						) : (
							<>
								label <span className="font-mono">{node.label}</span>
							</>
						)}{" "}
						· key{" "}
						{[
							...node.inherited.map((i) => i.property),
							...node.properties,
						].find((p) => p.key)?.name ?? "none"}{" "}
						·{" "}
						<Link
							to={modelPaths.model(graph, m.name, "types")}
							className="hover:underline"
						>
							{m.name}
						</Link>
					</span>
					<span className="flex-1" />
					<AddToAssistant
						chip={{
							kind: "type",
							ref: `${m.name}/${node.key}`,
							label: `${m.name}.${node.name}`,
						}}
					/>
					{editable && (
						<>
							<Button
								variant="ghost"
								size="sm"
								onClick={() => setRenaming(true)}
							>
								<Pencil /> Rename
							</Button>
							<Button
								variant="outline"
								size="sm"
								onClick={() => setEditing(null)}
							>
								<Plus /> Add property
							</Button>
						</>
					)}
				</div>
				{node.iri && (
					<a
						href={node.iri}
						target="_blank"
						rel="noreferrer"
						className="w-fit font-mono text-muted-foreground text-sm hover:underline"
					>
						{node.iri}
					</a>
				)}
				{node.description && (
					<p className="text-muted-foreground">{node.description}</p>
				)}
				<TypeKind
					model={m}
					node={node}
					editable={editable}
					onChange={(body) =>
						draft.mutate({ op: "change-node", key: node.key, body })
					}
				/>
				<TypeGeo
					node={node}
					editable={editable}
					onChange={(body) =>
						draft.mutate({ op: "change-node", key: node.key, body })
					}
				/>
				<div className="overflow-x-auto rounded-control border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>Property</TableHead>
								<TableHead>Range</TableHead>
								<TableHead>Property in DB</TableHead>
								<TableHead>Flags</TableHead>
								<TableHead>Index</TableHead>
								<TableHead>Staged</TableHead>
								{editable && <TableHead className="w-20" />}
							</TableRow>
						</TableHeader>
						<TableBody>
							{node.properties.map((p) => {
								const change = stagedOn(p.name);
								return (
									<TableRow key={p.name}>
										<TableCell className="font-semibold">{p.name}</TableCell>
										<TableCell>{p.range ?? "string"}</TableCell>
										<TableCell className="font-mono text-muted-foreground">
											{p.property ?? p.name}
										</TableCell>
										<TableCell className="text-muted-foreground">
											{describe.flags(p)}
										</TableCell>
										<TableCell>{describe.index(p)}</TableCell>
										<TableCell
											className={
												change ? "text-warning" : "text-muted-foreground"
											}
										>
											{change ? change.kind : "—"}
										</TableCell>
										{editable && (
											<TableCell className="flex gap-1">
												<Button
													variant="ghost"
													size="icon-xs"
													aria-label={`Edit ${p.name}`}
													onClick={() => setEditing(p)}
												>
													<Pencil />
												</Button>
												<Button
													variant="ghost"
													size="icon-xs"
													aria-label={`Remove ${p.name}`}
													onClick={() =>
														save(
															node.properties.filter((x) => x.name !== p.name),
														)
													}
												>
													<Trash2 />
												</Button>
											</TableCell>
										)}
									</TableRow>
								);
							})}
						</TableBody>
					</Table>
				</div>
				<p className="text-muted-foreground text-sm">
					Publishing creates the declared indexes and uniqueness constraints in
					the database, where it manages them.
				</p>
				<InheritedProperties graph={graph} model={m} node={node} />
				{draft.isError && editing === undefined && (
					<p role="alert" className="text-destructive text-sm">
						{problemMessage(draft.error)}
					</p>
				)}
			</div>
			<PropertyDialog
				owner={node.name}
				initial={editing ?? null}
				open={editing !== undefined}
				onOpenChange={(o) => !o && setEditing(undefined)}
				onSave={saveProperty}
				pending={draft.isPending}
				error={draft.isError ? problemMessage(draft.error) : null}
			/>
			<RenameDialog
				open={renaming}
				onOpenChange={setRenaming}
				name={node.name}
				label={node.label}
				onSave={(name, label) =>
					draft.mutate(
						{
							op: "change-node",
							key: node.key,
							body: { name, label: label || null },
						},
						{ onSuccess: () => setRenaming(false) },
					)
				}
			/>
			{m.draft && (
				<PublishDialog
					graph={graph}
					model={m}
					open={publishing}
					onOpenChange={setPublishing}
				/>
			)}
		</div>
	);
}
