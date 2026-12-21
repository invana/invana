/**
 * The card a selected node type opens on a board, as `<ModellerApp card>`
 * parts: what it maps to, its key, its records, the models that also hold it
 * through an anchor, the edge types and stitches that touch it, and the ways
 * to edit it, open it or delete it from the draft. The board draws it left of
 * its rail, so the right region stays the assistant's.
 */
import type { ModellerCard } from "@invana/canvas-ui";
import { dataVar } from "@invana/styling/color";
import { Button } from "@invana/ui";
import { Pencil, Trash2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";
import { AddToAssistant } from "@/assistant/AddToAssistant";
import { drawnVersion } from "./board";
import { modelPaths } from "./paths";
import {
	type ModelInfo,
	type StitchInfo,
	useGlobalModel,
	useModelCounts,
} from "./queries";
import { DeleteTypeDialog, EditTypeDialog } from "./TypeDialogs";
import { TypeIconPicker } from "./TypeIcon";

/** A section's small muted heading, with its count when it has one: `EDGE TYPES · 2`. */
function Heading({ children, count }: { children: string; count?: number }) {
	return (
		<h3 className="font-semibold text-muted-foreground text-xs uppercase tracking-wide">
			{children}
			{count === undefined ? "" : ` · ${count}`}
		</h3>
	);
}

/** One stitch as a line: `country ≡ NewsArticles.Country`, or `City -[SERVED_BY]→ airport` for a relationship. */
function stitchLine(s: StitchInfo): string {
	return s.kind === "relationship"
		? `${s.from_type} -[${s.name ?? s.type ?? "relationship"}]→ ${s.to_type}`
		: `${s.from_type} ≡ ${s.to_model}.${s.to_type}`;
}

/**
 * The card for node type `type` of `model`, or `null` when none is selected or
 * the drawn version has no such type. Call it on every render.
 */
export function useTypeCard({
	graph,
	model,
	type,
	onClose,
}: {
	graph: string;
	model: ModelInfo | undefined;
	/** The node type's name. */
	type: string | null;
	onClose: () => void;
}): ModellerCard | null {
	const counts = useModelCounts(graph, model?.name ?? "", Boolean(model));
	const global = useGlobalModel(graph).data;
	const [editing, setEditing] = useState(false);
	const [deleting, setDeleting] = useState(false);
	const version = model ? drawnVersion(model) : undefined;
	const node = type
		? version?.node_types.find((t) => t.name === type)
		: undefined;
	if (!model || !version || !node) return null;

	const key = node.properties.find((p) => p.key);
	const records = counts.data?.types.find(
		(t) => t.kind === "node" && t.type === node.name,
	)?.count;
	const edges = version.edge_types.filter(
		(e) => e.source === node.name || e.target === node.name,
	);
	const stitches = (global?.stitches ?? []).filter(
		(s) =>
			s.state === "active" &&
			((s.from_model === model.name && s.from_type === node.name) ||
				(s.to_model === model.name && s.to_type === node.name)),
	);
	const anchors = stitches.filter((s) => s.kind === "anchor");
	const hueOf = (name: string) =>
		global?.models.find((m) => m.name === name)?.hue;
	const versions = [
		model.active ? `v${model.active} active` : null,
		model.draft ? `v${model.draft} draft` : null,
	]
		.filter(Boolean)
		.join(" · ");

	const dot = (hue: number | undefined): ReactNode => (
		<span
			aria-hidden
			className="mt-1.5 size-2 shrink-0 self-start rounded-full bg-muted-foreground"
			style={hue ? { background: dataVar(hue) } : undefined}
		/>
	);

	return {
		label: `${node.name}, selected`,
		icon: (
			<span
				aria-hidden
				className="size-2.5 shrink-0 rounded-full"
				style={{ background: dataVar(model.hue) }}
			/>
		),
		title: (
			<span className="flex items-baseline gap-2">
				<span className="font-semibold">{node.name}</span>
				<span className="font-normal text-muted-foreground">
					{model.name} · node type
				</span>
			</span>
		),
		aside: (
			<AddToAssistant
				icon
				chip={{
					kind: "type",
					ref: `${model.name}/${node.key}`,
					label: `${model.name}.${node.name}`,
				}}
			/>
		),
		body: (
			<div className="flex flex-col gap-3">
				<dl className="grid grid-cols-[96px_1fr] gap-y-1.5">
					<dt className="self-center text-muted-foreground">Icon</dt>
					<dd>
						<TypeIconPicker
							graph={graph}
							model={model.name}
							type={node}
							hue={model.hue}
						/>
					</dd>
					<dt className="text-muted-foreground">Label in DB</dt>
					<dd className="font-mono">{node.label}</dd>
					<dt className="text-muted-foreground">Key</dt>
					<dd>{key?.name ?? "none"}</dd>
					<dt className="text-muted-foreground">Properties</dt>
					<dd>{node.properties.length}</dd>
					<dt className="text-muted-foreground">Records</dt>
					<dd>{records === undefined ? "—" : records.toLocaleString()}</dd>
					<dt className="text-muted-foreground">Version</dt>
					<dd>{versions || "—"}</dd>
				</dl>
				{anchors.length > 0 && (
					<section className="flex flex-col gap-1.5">
						<Heading>Also held by</Heading>
						<ul className="flex flex-col gap-1.5">
							{anchors.map((s) => {
								const here =
									s.from_model === model.name && s.from_type === node.name;
								const other = here
									? { model: s.to_model, type: s.to_type }
									: { model: s.from_model, type: s.from_type };
								const mine = here ? s.from_property : s.to_property;
								const theirs = here ? s.to_property : s.from_property;
								return (
									<li key={s.id} className="flex items-start gap-2">
										{dot(hueOf(other.model))}
										<span className="flex min-w-0 flex-1 flex-col">
											<span>
												{other.model}.{other.type}
											</span>
											<span className="text-muted-foreground text-xs">
												on {mine} = {theirs} ·{" "}
												{s.crossings === null
													? "not counted"
													: `${s.crossings.toLocaleString()} joined`}
											</span>
										</span>
										<span className="text-muted-foreground">anchor</span>
									</li>
								);
							})}
						</ul>
					</section>
				)}
				{edges.length > 0 && (
					<section className="flex flex-col gap-1.5">
						<Heading count={edges.length}>Edge types</Heading>
						<ul className="flex flex-col gap-1">
							{edges.map((e) => (
								<li key={e.key}>
									{e.name} · {e.source} → {e.target}
								</li>
							))}
						</ul>
					</section>
				)}
				{stitches.length > 0 && (
					<section className="flex flex-col gap-1.5">
						<Heading count={stitches.length}>Stitches</Heading>
						<ul className="flex flex-col gap-1">
							{stitches.map((s) => (
								<li key={s.id} className="flex items-center gap-2">
									<span className="min-w-0 flex-1 truncate">
										{stitchLine(s)}
									</span>
									<Link
										to={modelPaths.stitch(graph, s.id)}
										className="text-muted-foreground hover:text-foreground"
									>
										Inspect
									</Link>
								</li>
							))}
						</ul>
					</section>
				)}
				<EditTypeDialog
					graph={graph}
					model={model}
					type={node}
					open={editing}
					onOpenChange={setEditing}
					onSaved={(name) => name !== node.name && onClose()}
				/>
				<DeleteTypeDialog
					graph={graph}
					model={model}
					type={node}
					inActive={model.active !== null}
					open={deleting}
					onOpenChange={setDeleting}
					onDeleted={onClose}
				/>
			</div>
		),
		footer: (
			<>
				<Button type="button" size="sm" onClick={() => setEditing(true)}>
					<Pencil /> Edit
				</Button>
				<Button asChild variant="outline" size="sm">
					<Link to={modelPaths.type(graph, model.name, node.key)}>
						Open type
					</Link>
				</Button>
				<span className="flex-1" />
				<Button
					type="button"
					variant="ghost"
					size="icon-sm"
					aria-label={`Delete ${node.name} from the draft`}
					title={
						model.draft
							? `Delete ${node.name} from the draft`
							: "Delete it from a draft: start editing first"
					}
					disabled={!model.draft}
					onClick={() => setDeleting(true)}
				>
					<Trash2 />
				</Button>
			</>
		),
		onClose,
	};
}
