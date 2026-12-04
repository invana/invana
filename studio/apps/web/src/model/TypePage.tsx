/**
 * A node type: what it maps to, the ontology class it came from, its parent
 * and whether it is abstract (`TypeKind`), its own properties, then what it
 * inherits. In a draft, you add a property or open one in a
 * modal to edit it; the draft banner says what is staged and leads to
 * publishing.
 */

import {
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import { dataVar } from "@invana/styling/color";
import {
	Badge,
	Button,
	Dialog,
	DialogContent,
	DialogFooter,
	DialogHeader,
	DialogTitle,
	StatusDot,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
	Tabs,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { useCrumbName } from "@/app/crumbNames";
import { PageTitle } from "@/app/PageTitle";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { AddToAssistant } from "@/assistant/AddToAssistant";
import { drawnVersion, hueOf } from "./board";
import { describe } from "./describe";
import { isNotFound } from "./isNotFound";
import { PropertyDialog } from "./PropertyDialog";
import { PublishDialog } from "./PublishDialog";
import { modelPaths } from "./paths";
import { type Property, useDraft, useDraftCheck, useModel } from "./queries";
import {
	DeprecatedNote,
	StatusBadge,
	StatusMenu,
	TagChips,
	TagsPopover,
} from "./standing";
import { TypeHistory } from "./TypeHistory";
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
	const form = useForm<FieldValues>({
		defaultValues: { rename: { name, label } },
	});
	const n = (form.watch("rename.name") as string) ?? "";
	// Each opening starts from the type's current name and label.
	useEffect(() => {
		if (open) form.reset({ rename: { name, label } });
	}, [open, name, label, form]);
	const submit = form.handleSubmit((values) =>
		onSave(values.rename.name.trim(), values.rename.label.trim()),
	);
	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent>
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>Rename {name}</DialogTitle>
							</DialogHeader>
							<FormField.ObjectField
								control={form.control}
								name="rename"
								fields={[
									{
										name: "name",
										type: "text",
										label: "Name",
										autoFocus: true,
										colSpan: 2,
									},
									{
										name: "label",
										type: "text",
										label: "Label in DB",
										colSpan: 2,
									},
								]}
								labelPosition="top"
								columns={2}
							/>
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
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}

export function TypePage() {
	const { graph = "", model: modelName = "", type: key = "" } = useParams();
	const model = useModel(graph, modelName);
	const draft = useDraft(graph, modelName);
	const check = useDraftCheck(graph, modelName, Boolean(model.data?.draft));
	const [editing, setEditing] = useState<Property | null | undefined>(
		undefined,
	);
	const [renaming, setRenaming] = useState(false);
	const [publishing, setPublishing] = useState(false);
	const [params, setParams] = useSearchParams();
	const tab = params.get("tab") === "history" ? "history" : "properties";
	const named = model.data
		? drawnVersion(model.data)?.node_types.find((t) => t.key === key)?.name
		: undefined;
	useCrumbName(key, named);

	if (model.isPending) return <Loading />;
	if (model.isError)
		return isNotFound(model.error) ? (
			<NotFound
				thing="Model"
				backTo={modelPaths.global(graph)}
				backLabel="Global model"
			/>
		) : (
			<div className="p-6">
				<ErrorAlert error={model.error} onRetry={() => void model.refetch()} />
			</div>
		);
	const m = model.data;
	const node = drawnVersion(m)?.node_types.find((t) => t.key === key);
	if (!node)
		return (
			<NotFound
				thing="Type"
				backTo={modelPaths.model(graph, modelName, "types")}
				backLabel={`${modelName}'s types`}
			/>
		);
	const editable = m.draft !== null;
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

					<Button size="xs" onClick={() => setPublishing(true)}>
						Review and publish
					</Button>
				</div>
			)}
			<div className="flex flex-col gap-4 p-6">
				<PageTitle
					title={
						<span className="flex items-center gap-2.5">
							<span
								aria-hidden
								className="size-3 shrink-0 rounded-full"
								style={{ background: dataVar(hueOf(m.name)) }}
							/>
							{node.name}
						</span>
					}
					lead={
						<span className="flex flex-wrap items-center gap-2">
							<Badge variant="outline">node type</Badge>
							<StatusBadge status={node.status} />
							<TagChips tags={node.tags} />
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
					}
					actions={
						<>
							<AddToAssistant
								chip={{
									kind: "type",
									ref: `${m.name}/${node.key}`,
									label: `${m.name}.${node.name}`,
								}}
							/>
							{editable && (
								<>
									<StatusMenu
										status={node.status}
										onChange={(status) =>
											draft.mutate({
												op: "change-node",
												key: node.key,
												body: { status },
											})
										}
									/>
									<TagsPopover
										graph={graph}
										tags={node.tags}
										onChange={(tags) =>
											draft.mutate({
												op: "change-node",
												key: node.key,
												body: { tags },
											})
										}
									/>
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
						</>
					}
				/>
				{node.status === "deprecated" && <DeprecatedNote />}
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
				<Tabs
					value={tab}
					onValueChange={(v) => setParams(v === "history" ? { tab: v } : {})}
				>
					<TabsList>
						<TabsTrigger value="properties">
							Properties · {node.properties.length}
						</TabsTrigger>
						<TabsTrigger value="history">History</TabsTrigger>
					</TabsList>
				</Tabs>
				{tab === "history" && (
					<TypeHistory graph={graph} model={m.name} typeKey={node.key} />
				)}
				{tab === "properties" && (
					<>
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
										<TableHead>Status</TableHead>
										<TableHead>Tags</TableHead>
										<TableHead>Staged</TableHead>
										{editable && <TableHead className="w-20" />}
									</TableRow>
								</TableHeader>
								<TableBody>
									{node.properties.map((p) => {
										const change = stagedOn(p.name);
										return (
											<TableRow key={p.name}>
												<TableCell className="font-semibold">
													{p.name}
												</TableCell>
												<TableCell>{p.range ?? "string"}</TableCell>
												<TableCell className="font-mono text-muted-foreground">
													{p.property ?? p.name}
												</TableCell>
												<TableCell className="text-muted-foreground">
													{describe.flags(p)}
												</TableCell>
												<TableCell>{describe.index(p)}</TableCell>
												<TableCell>
													<StatusBadge status={p.status} always />
												</TableCell>
												<TableCell>
													<TagChips tags={p.tags} />
												</TableCell>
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
																	node.properties.filter(
																		(x) => x.name !== p.name,
																	),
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
							Publishing creates the declared indexes and uniqueness constraints
							in the database, where it manages them.
						</p>
						<InheritedProperties graph={graph} model={m} node={node} />
					</>
				)}
				{draft.isError && editing === undefined && (
					<ErrorAlert error={draft.error} title="That didn't work" />
				)}
			</div>
			<PropertyDialog
				graph={graph}
				owner={node.name}
				initial={editing ?? null}
				taken={node.properties.map((x) => x.name)}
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
