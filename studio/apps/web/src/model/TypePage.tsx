/**
 * A node type, as canvas board *airport, a node type* (`type`) draws it: its
 * name, label, key and the engine's record count, Load into, its parent and
 * whether it is abstract (`TypeKind`), then the tabs **Properties** (its own,
 * then what it inherits, each with its Role: the half of the type's `geo` it
 * is), **Edge types** (the model's edge types with this type at an end),
 * **LinkML** (the type as the engine exports it) and **History**. In a draft
 * you add a property or open one in a sheet at the right to edit it; the draft
 * banner says what is staged and leads to publishing. Status and tags are not
 * shown: they leave the open-source Studio with Governance.
 */

import {
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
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
import { Copy, Pencil, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { useCrumbName } from "@/app/crumbNames";
import { count, PageTitle } from "@/app/PageTitle";
import { usePageStatus } from "@/app/StatusBar";
import { ErrorAlert, Loading, NotFound } from "@/app/states";
import { drawnVersion } from "./board";
import { describe } from "./describe";
import { isNotFound } from "./isNotFound";
import { PropertyModal, type Role } from "./PropertyModal";
import { PublishDialog } from "./PublishDialog";
import { modelPaths } from "./paths";
import {
	type ModelInfo,
	type NodeTypeInfo,
	type Property,
	useDraft,
	useDraftCheck,
	useModel,
	useModelCounts,
	useTypeHistory,
	useTypeLinkml,
} from "./queries";
import {
	DeprecatedNote,
	StatusBadge,
	StatusMenu,
	TagChips,
	TagsPopover,
} from "./standing";
import { TypeHistory } from "./TypeHistory";
import { TypeIconPicker } from "./TypeIcon";
import { InheritedProperties, TypeKind } from "./TypeKind";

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

type Tab = "properties" | "edges" | "history" | "linkml";
const TABS: Tab[] = ["properties", "edges", "history", "linkml"];
type Geo = { lat: string; lon: string };

/** The model's edge types with `node` at an end, as the drawn version holds them. */
function EdgeTypesTab({
	model,
	node,
}: {
	model: ModelInfo;
	node: NodeTypeInfo;
}) {
	const edges = (drawnVersion(model)?.edge_types ?? []).filter(
		(e) => e.source_key === node.key || e.target_key === node.key,
	);
	if (edges.length === 0)
		return (
			<p className="text-muted-foreground">
				No edge type of {model.name} has {node.name} at an end.
			</p>
		);
	return (
		<Table>
			<TableHeader>
				<TableRow>
					<TableHead>Edge type</TableHead>
					<TableHead>Type in DB</TableHead>
					<TableHead>From → to</TableHead>
					<TableHead className="text-right">Properties</TableHead>
				</TableRow>
			</TableHeader>
			<TableBody>
				{edges.map((e) => (
					<TableRow key={e.key}>
						<TableCell className="font-semibold">{e.name}</TableCell>
						<TableCell className="font-mono text-muted-foreground">
							{e.type}
						</TableCell>
						<TableCell>
							{e.source} → {e.target}
						</TableCell>
						<TableCell className="text-right">
							{e.properties.length.toLocaleString()}
						</TableCell>
					</TableRow>
				))}
			</TableBody>
		</Table>
	);
}

/** The type as the engine exports it in LinkML, read only, with Copy. */
function LinkmlTab({
	graph,
	model,
	node,
}: {
	graph: string;
	model: ModelInfo;
	node: NodeTypeInfo;
}) {
	const version = drawnVersion(model)?.number;
	const text = useTypeLinkml(graph, model.name, node.name, version, true);
	if (text.isError)
		return (
			<ErrorAlert error={text.error} onRetry={() => void text.refetch()} />
		);
	if (text.data === undefined) return <Loading />;
	return (
		<div className="flex flex-col gap-2">
			<div className="flex items-center gap-2">
				<span className="text-muted-foreground text-sm">
					{node.name} in LinkML, from v{version}
					{model.draft === version ? " (the draft)" : ""}
				</span>
				<span className="grow" />
				<Button
					size="sm"
					variant="outline"
					onClick={() => void navigator.clipboard.writeText(text.data)}
				>
					<Copy /> Copy
				</Button>
			</div>
			<pre className="overflow-auto border bg-muted p-4 font-mono text-sm">
				{text.data}
			</pre>
		</div>
	);
}

export function TypePage() {
	const { graph = "", model: modelName = "", type: key = "" } = useParams();
	const model = useModel(graph, modelName);
	const draft = useDraft(graph, modelName);
	const check = useDraftCheck(graph, modelName, Boolean(model.data?.draft));
	const counts = useModelCounts(graph, modelName).data;
	const history = useTypeHistory(graph, modelName, key);
	const [editing, setEditing] = useState<Property | null | undefined>(
		undefined,
	);
	const [renaming, setRenaming] = useState(false);
	const [publishing, setPublishing] = useState(false);
	// The compact Extends control, opened on a plain type to give it a parent.
	const [kindOpen, setKindOpen] = useState(false);
	// One half of a geo picked through a property's Role, waiting for the other.
	const [halfGeo, setHalfGeo] = useState<Partial<Geo> | null>(null);
	const [params, setParams] = useSearchParams();
	const asked = params.get("tab") as Tab | null;
	const tab: Tab = asked && TABS.includes(asked) ? asked : "properties";
	const drawn = model.data ? drawnVersion(model.data) : null;
	const shown = drawn?.node_types.find((t) => t.key === key);
	useCrumbName(key, shown?.name);
	const issues = check.data?.issues.length;
	const m0 = model.data;
	usePageStatus(
		m0 && shown
			? `${m0.name} · ${shown.name} · ${count(shown.properties.length, "property", "properties")}`
			: null,
		m0?.draft
			? `v${m0.draft} draft · ${m0.staged} staged${issues === undefined ? "" : issues ? ` · ${count(issues, "issue")}` : " · valid"}`
			: undefined,
		issues ? "destructive" : issues === 0 ? "success" : "warning",
	);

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
	const node = shown;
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
	const records = counts?.types.find(
		(c) => c.kind === "node" && c.type === node.name,
	)?.count;
	const key0 = [
		...node.inherited.map((i) => i.property),
		...node.properties,
	].find((p) => p.key)?.name;
	const activeNode = m.active_version?.node_types.find(
		(t) => t.key === node.key,
	);
	const geo: Partial<Geo> = halfGeo ?? {
		lat: node.geo?.lat ?? undefined,
		lon: node.geo?.lon ?? undefined,
	};
	const roleOf = (name: string): Role =>
		geo.lat === name ? "lat" : geo.lon === name ? "lon" : "none";
	const roleText = (name: string) => {
		const role = roleOf(name);
		return role === "lat"
			? "geo · latitude"
			: role === "lon"
				? "geo · longitude"
				: "—";
	};

	/** Save the type's properties, and its geo when a Role completed or cleared it. */
	const save = (properties: Property[], nextGeo?: Partial<Geo>) => {
		const body: { properties: Property[]; geo?: Geo | null } = { properties };
		if (nextGeo) {
			if (nextGeo.lat && nextGeo.lon) {
				body.geo = { lat: nextGeo.lat, lon: nextGeo.lon };
				setHalfGeo(null);
			} else if (!nextGeo.lat && !nextGeo.lon) {
				body.geo = null;
				setHalfGeo(null);
			} else setHalfGeo(nextGeo);
		}
		draft.mutate(
			{ op: "change-node", key: node.key, body },
			{ onSuccess: () => setEditing(undefined) },
		);
	};
	const saveProperty = (p: Property, role: Role) => {
		const old = editing?.name ?? p.name;
		const others = node.properties.filter((x) => x.name !== old);
		const at = editing
			? node.properties.findIndex((x) => x.name === editing.name)
			: -1;
		const next = [...others];
		next.splice(at >= 0 ? at : next.length, 0, p);
		// The geo this property's Role leaves: its old name dropped, its new role set.
		const without = {
			lat: geo.lat === old ? undefined : geo.lat,
			lon: geo.lon === old ? undefined : geo.lon,
		};
		const nextGeo =
			role === "lat"
				? { ...without, lat: p.name }
				: role === "lon"
					? { ...without, lon: p.name }
					: without;
		const changed = nextGeo.lat !== geo.lat || nextGeo.lon !== geo.lon;
		save(next, changed ? nextGeo : undefined);
	};
	const remove = (name: string) => {
		const nextGeo = {
			lat: geo.lat === name ? undefined : geo.lat,
			lon: geo.lon === name ? undefined : geo.lon,
		};
		const changed = nextGeo.lat !== geo.lat || nextGeo.lon !== geo.lon;
		save(
			node.properties.filter((x) => x.name !== name),
			changed ? nextGeo : undefined,
		);
	};
	/** What the draft changed on a property, as the board words it: `range string → date · index range`. */
	const stagedText = (name: string) => {
		const change = stagedOn(name);
		if (!change) return null;
		if (change.kind === "changed" && change.before && change.after) {
			const was = change.before.split(" · ");
			const now = change.after.split(" · ");
			const parts = [
				was[0] !== now[0] && `range ${was[0]} → ${now[0]}`,
				...now.slice(1).filter((t) => !was.includes(t)),
				...was
					.slice(1)
					.filter((t) => !now.includes(t))
					.map((t) => `no ${t}`),
			].filter(Boolean);
			if (parts.length) return parts.join(" · ");
		}
		return change.kind;
	};
	const suggested = node.geo_suggested;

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
							<TypeIconPicker
								graph={graph}
								model={m.name}
								type={node}
								hue={m.hue}
							/>
							{node.name}
						</span>
					}
					badges={
						<>
							<Badge variant="outline">node type</Badge>
							<StatusBadge status={node.status} />
							<TagChips tags={node.tags} />
							<span className="flex flex-wrap items-center gap-1 text-muted-foreground text-sm">
								{node.abstract ? (
									"abstract"
								) : (
									<>
										label <span className="font-mono">{node.label}</span>
									</>
								)}{" "}
								· key {key0 ?? "none"}
								{node.extends && (
									<>
										{" "}
										· extends{" "}
										<Link
											to={modelPaths.type(
												graph,
												m.name,
												drawn?.node_types.find((t) => t.name === node.extends)
													?.key ?? "",
											)}
											className="hover:underline"
										>
											{node.extends}
										</Link>
									</>
								)}
								{records !== undefined && !node.abstract && (
									<>
										{" "}
										·{" "}
										<Link
											to={modelPaths.records(graph, m.name, node.name)}
											className="hover:underline"
										>
											{records.toLocaleString()}{" "}
											{records === 1 ? "record" : "records"}
										</Link>
									</>
								)}
							</span>
						</>
					}
					lead={
						node.iri ? (
							<a
								href={node.iri}
								target="_blank"
								rel="noreferrer"
								className="font-mono text-sm hover:underline"
							>
								{node.iri}
							</a>
						) : undefined
					}
					actions={
						editable && (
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
						)
					}
				/>
				{node.status === "deprecated" && <DeprecatedNote />}
				{(node.extends || node.abstract || kindOpen) && (
					<TypeKind
						model={m}
						node={node}
						editable={editable}
						onChange={(body) =>
							draft.mutate({ op: "change-node", key: node.key, body })
						}
					/>
				)}
				<Tabs
					variant="underline"
					value={tab}
					onValueChange={(v) => setParams(v === "properties" ? {} : { tab: v })}
				>
					<TabsList>
						<TabsTrigger
							value="properties"
							count={node.properties.length + node.inherited.length}
						>
							Properties
						</TabsTrigger>
						<TabsTrigger
							value="edges"
							count={
								(drawn?.edge_types ?? []).filter(
									(e) => e.source_key === node.key || e.target_key === node.key,
								).length
							}
						>
							Edge types
						</TabsTrigger>
						<TabsTrigger value="history" count={history.data?.length}>
							History
						</TabsTrigger>
						<TabsTrigger value="linkml">LinkML</TabsTrigger>
					</TabsList>
				</Tabs>
				{tab === "history" && (
					<TypeHistory graph={graph} model={m.name} typeKey={node.key} />
				)}
				{tab === "edges" && <EdgeTypesTab model={m} node={node} />}
				{tab === "linkml" && <LinkmlTab graph={graph} model={m} node={node} />}
				{tab === "properties" && (
					<>
						{editable && !node.extends && !node.abstract && !kindOpen && (
							<div>
								<Button
									variant="ghost"
									size="sm"
									onClick={() => setKindOpen(true)}
								>
									Extends: none
								</Button>
							</div>
						)}
						{halfGeo && (
							<p role="status" className="text-warning text-sm">
								{halfGeo.lat
									? `${halfGeo.lat} is geo · latitude; give another property the role geo · longitude to place ${node.name} on a map.`
									: `${halfGeo.lon} is geo · longitude; give another property the role geo · latitude to place ${node.name} on a map.`}
							</p>
						)}
						{node.geo_from && (
							<p className="text-muted-foreground text-sm">
								Its geo roles come from {node.geo_from}.
							</p>
						)}
						{editable &&
							!node.geo &&
							!halfGeo &&
							suggested?.lat &&
							suggested.lon && (
								<div className="flex items-center gap-2 text-sm">
									<span className="text-muted-foreground">
										{suggested.lat} and {suggested.lon} look like a latitude and
										a longitude.
									</span>
									<Button
										size="xs"
										variant="outline"
										onClick={() =>
											draft.mutate({
												op: "change-node",
												key: node.key,
												body: {
													geo: {
														lat: suggested.lat ?? "",
														lon: suggested.lon ?? "",
													},
												},
											})
										}
									>
										Give them the geo roles
									</Button>
								</div>
							)}
						<section
							aria-labelledby="own-title"
							className="flex flex-col gap-2"
						>
							{node.inherited.length > 0 && (
								<h2 id="own-title" className="font-semibold">
									Its own · {node.properties.length}
								</h2>
							)}
							<div className="overflow-x-auto">
								<Table>
									<TableHeader>
										<TableRow>
											<TableHead>Property</TableHead>
											<TableHead>Range</TableHead>
											<TableHead>Property in DB</TableHead>
											<TableHead>Flags</TableHead>
											<TableHead>Index</TableHead>
											<TableHead>Role</TableHead>
											<TableHead>Status</TableHead>
											<TableHead>Tags</TableHead>
											<TableHead>Staged</TableHead>
											{editable && (
												<TableHead className="w-20">
													<span className="sr-only">Actions</span>
												</TableHead>
											)}
										</TableRow>
									</TableHeader>
									<TableBody>
										{node.properties.map((p) => {
											const change = stagedText(p.name);
											return (
												<TableRow
													key={p.name}
													className={
														editing?.name === p.name ? "bg-primary/10" : ""
													}
												>
													<TableCell className="font-mono font-semibold">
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
													<TableCell
														className={
															roleOf(p.name) === "none"
																? "text-muted-foreground"
																: ""
														}
													>
														{roleText(p.name)}
													</TableCell>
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
														{change ?? "—"}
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
																onClick={() => remove(p.name)}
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
						</section>
						<InheritedProperties
							graph={graph}
							model={m}
							node={node}
							roleOf={roleText}
						/>
						<p className="text-muted-foreground text-sm">
							Indexes and constraints are declared here. Publishing never
							changes the database; the Database page shows where the two
							differ.
						</p>
					</>
				)}
				{draft.isError && editing === undefined && (
					<ErrorAlert error={draft.error} title="That didn't work" />
				)}
			</div>
			<PropertyModal
				graph={graph}
				owner={node.name}
				initial={editing ?? null}
				note={
					editing
						? stagedOn(editing.name)
							? stagedOn(editing.name)?.kind === "added"
								? "added in draft"
								: "changed in draft"
							: undefined
						: undefined
				}
				role={editing ? roleOf(editing.name) : "none"}
				active={
					editing
						? (activeNode?.properties.find((x) => x.name === editing.name) ??
							null)
						: null
				}
				activeVersion={m.active ?? null}
				taken={node.properties.map((p) => p.name)}
				open={editing !== undefined}
				onOpenChange={(open) => !open && setEditing(undefined)}
				onSave={saveProperty}
				onRemove={() => editing && remove(editing.name)}
				pending={draft.isPending}
				error={draft.error}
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
