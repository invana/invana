/**
 * Links — where two domain models meet, and the union that follows.
 *
 * The hi-fi (`Model · Links and the global model`) draws three stacked things,
 * and the order is the argument: **Anchors**, then **Relationships**, then the
 * **Global model** as a derived table. The last one has no `add` because there
 * is nothing to add — the union is computed on read (stitch-models.md ST3), so
 * this panel shows counts and what they were derived from rather than rows you
 * could edit.
 *
 * Two sentences on this surface are load-bearing:
 *
 * - *anchor links, never merges* (ST2). Both nodes stay; queries traverse.
 * - *derived at read time — never edited* (ST3). There is no row behind it.
 *
 * The physical mirror's label count sits beside the derived counts and is never
 * added into them (ST7): what the database holds is not what the model says.
 */

import {
	useGlobalModelQuery,
	useModelLinksQuery,
	useRemoveLinkMutation,
} from "@/hooks/queries/useModels";
import { DeclareLinkDialog } from "@/pages/graphs-detail/features/connect-and-model/DeclareLinkDialog";
import { ListPanelChrome } from "@/pages/graphs-detail/shared/ListPanel";
import {
	PanelSection,
	PanelStatusBar,
	StatusCount,
	StatusCrumb,
} from "@/pages/graphs-detail/shared/PanelChrome";
import type { ModelLink } from "@/types/models";
import { Spinner } from "@invana/ui";
import { Link2, Plus, Trash2 } from "lucide-react";
import { useState } from "react";

interface Props {
	username: string;
	graphSlug: string;
	onClose?: () => void;
	/** Labels the physical mirror reported, shown beside the derived counts (ST7). */
	physicalLabelCount?: number;
	/** Draws the global model in the main area. */
	onOpenCanvas?: () => void;
}

export function LinksPanel({
	username,
	graphSlug,
	onClose,
	physicalLabelCount,
	onOpenCanvas,
}: Props) {
	const [declaring, setDeclaring] = useState<"anchor" | "relationship" | null>(
		null,
	);
	const links = useModelLinksQuery(username, graphSlug);
	const globalModel = useGlobalModelQuery(username, graphSlug);
	const remove = useRemoveLinkMutation(username, graphSlug);

	const rows = links.data ?? [];
	const anchors = rows.filter((l) => l.kind === "anchor");
	const relationships = rows.filter((l) => l.kind === "relationship");
	const derived = globalModel.data;

	return (
		<>
			<ListPanelChrome
				tab={{ value: "links", label: "Links", icon: Link2 }}
				onRefresh={() => {
					links.refetch();
					globalModel.refetch();
				}}
				isRefreshing={links.isFetching || globalModel.isFetching}
				onClose={onClose}
				listControls={false}
			>
				{() => (
					<div className="flex h-full min-h-0 flex-col">
						<div className="min-h-0 flex-1 overflow-y-auto">
							<PanelSection
								title="Anchors"
								hint={`${anchors.length}`}
								action={<AddButton onClick={() => setDeclaring("anchor")} />}
							>
								{links.isLoading ? (
									<Spinner />
								) : anchors.length === 0 ? (
									<p className="text-sm text-muted-foreground">
										No anchors. An anchor says two types are the same entity,
										resolved by a property you name — it links, it never merges.
									</p>
								) : (
									anchors.map((link) => (
										<LinkRow
											key={link.id}
											link={link}
											onRemove={() => remove.mutate(link.id)}
										/>
									))
								)}
							</PanelSection>

							<PanelSection
								title="Relationships"
								hint={`${relationships.length}`}
								action={
									<AddButton onClick={() => setDeclaring("relationship")} />
								}
							>
								{relationships.length === 0 ? (
									<p className="text-sm text-muted-foreground">
										No relationship links. One declares a cross-model edge type;
										its records arrive in a dataset like any other data.
									</p>
								) : (
									relationships.map((link) => (
										<LinkRow
											key={link.id}
											link={link}
											onRemove={() => remove.mutate(link.id)}
										/>
									))
								)}
							</PanelSection>

							<PanelSection title="Global model" hint="derived">
								{globalModel.isLoading || !derived ? (
									<Spinner />
								) : (
									<div className="space-y-1.5 text-sm">
										<DerivedRow
											label="Node types"
											count={derived.node_types.length}
											from={
												derived.collapsed.length
													? `${derived.model_count} models · ${derived.collapsed[0]} once, across ${countModelsFor(derived.collapsed[0], derived)} `
													: `${derived.model_count} models`
											}
										/>
										<DerivedRow
											label="Edge types"
											count={derived.edge_types.length}
											from={`${derived.model_count} models`}
										/>
										<DerivedRow
											label="Links"
											count={derived.link_count}
											from={`${derived.anchor_count} anchors · ${derived.relationship_count} relationships`}
										/>
										<p className="pt-1 text-xs text-muted-foreground">
											derived at read time — never edited
											{physicalLabelCount !== undefined
												? ` · physical model introspected: ${physicalLabelCount} labels`
												: ""}
										</p>
										{onOpenCanvas ? (
											<button
												type="button"
												onClick={onOpenCanvas}
												className="text-xs text-primary hover:underline"
											>
												Draw the global model
											</button>
										) : null}
									</div>
								)}
							</PanelSection>
						</div>

						<PanelStatusBar
							left={<StatusCrumb active>Links</StatusCrumb>}
							middle={[
								<StatusCount key="anchors" tone="info">
									{anchors.length} anchors
								</StatusCount>,
								<StatusCount key="rels">
									{relationships.length} relationships
								</StatusCount>,
							]}
							right="anchor links, never merges"
						/>
					</div>
				)}
			</ListPanelChrome>

			<DeclareLinkDialog
				kind={declaring}
				username={username}
				graphSlug={graphSlug}
				onClose={() => setDeclaring(null)}
			/>
		</>
	);
}

function AddButton({ onClick }: { onClick: () => void }) {
	return (
		<button
			type="button"
			onClick={onClick}
			className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
		>
			<Plus className="h-3.5 w-3.5" /> add
		</button>
	);
}

function LinkRow({
	link,
	onRemove,
}: {
	link: ModelLink;
	onRemove: () => void;
}) {
	return (
		<div className="group flex items-start gap-2 border-b py-1.5 last:border-b-0">
			<span className="min-w-0 flex-1 text-sm">
				<span className="block truncate">
					<span className="font-medium">
						{link.source_model ? `${link.source_model}.` : ""}
						{link.source_type}
					</span>
					<span className="mx-1.5 text-muted-foreground">
						{link.kind === "anchor" ? "≡" : `-[${link.edge_type}]->`}
					</span>
					<span className="font-medium">
						{link.target_model ? `${link.target_model}.` : ""}
						{link.target_type}
					</span>
				</span>
				<span className="block truncate text-xs text-muted-foreground">
					{link.kind === "anchor"
						? `identity ${link.identity_property}${
								link.identity_match === "case_insensitive"
									? " · case-insensitive"
									: ""
							}`
						: link.dataset_id
							? "records from a dataset"
							: "records arrive with a dataset"}
				</span>
			</span>
			<button
				type="button"
				onClick={onRemove}
				title="Remove this link — the union stops spanning that pair"
				className="shrink-0 text-muted-foreground opacity-0 group-hover:opacity-100 hover:text-destructive"
			>
				<Trash2 className="h-3.5 w-3.5" />
			</button>
		</div>
	);
}

function DerivedRow({
	label,
	count,
	from,
}: {
	label: string;
	count: number;
	from: string;
}) {
	return (
		<div className="flex items-baseline gap-2">
			<span className="w-24 shrink-0 text-muted-foreground">{label}</span>
			<span className="w-10 shrink-0 font-medium tabular-nums">{count}</span>
			<span className="truncate text-xs text-muted-foreground">{from}</span>
		</div>
	);
}

function countModelsFor(
	name: string,
	derived: { node_types: { name: string; models: string[] }[] },
): number {
	return derived.node_types.find((t) => t.name === name)?.models.length ?? 0;
}
