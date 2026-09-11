import {
	useModelLinksQuery,
	useRemoveLinkMutation,
} from "@/hooks/queries/useModels";
import type { ModelSelection } from "@/pages/graphs-detail/features/connect-and-model/model/types";
import { DeclareLinkDialog } from "@/pages/graphs-detail/features/connect-and-model/stitch/components/DeclareLinkDialog";
import { PanelSection } from "@/pages/graphs-detail/shared/PanelChrome";
import { WorkRow } from "@/pages/graphs-detail/shared/WorkRow";
import type { LinkKind, ModelLink } from "@/types/models";
import {
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from "@invana/ui";
import { Plus, Trash2 } from "lucide-react";
import { useState } from "react";

/**
 * One model's links, and the way to declare another.
 *
 * A link joins **two** models, so this lists every link that touches the one on
 * screen — from either side — rather than pretending the model owns them. What
 * the model *does* own is the starting point: `add` is offered only while a node
 * type is selected, and the dialog opens with that type already filled in as the
 * source (stitch-models.md ST1 — declared, never inferred, and never re-asked).
 *
 * **Both kinds are declared from here** (ST11). An anchor and a relationship
 * link start from the same selected type and differ only in what the dialog
 * then asks for — an identity property, or an edge type and its dataset — so
 * `add` names the two rather than sending one of them somewhere else.
 */
export function LinksSection({
	username,
	graphSlug,
	versionId,
	selection,
	onOpenGlobalModel,
}: {
	username: string;
	graphSlug: string;
	/** The published version whose types can be linked. Drafts cannot (ST8). */
	versionId: string | null;
	selection: ModelSelection | null;
	onOpenGlobalModel?: () => void;
}) {
	const [declaring, setDeclaring] = useState<LinkKind | null>(null);
	const links = useModelLinksQuery(username, graphSlug);
	const remove = useRemoveLinkMutation(username, graphSlug);

	// Both directions. `Article ≡ Stock` is the same fact whether you are looking
	// at the news model or the market one.
	const mine = (links.data ?? []).filter(
		(l: ModelLink) =>
			l.source_version_id === versionId || l.target_version_id === versionId,
	);

	const canDeclare =
		!!versionId && selection?.kind === "node_type" && !!selection.name;
	const sourceKey = canDeclare ? `${versionId}::${selection.name}` : undefined;

	return (
		<>
			<PanelSection
				title="Links"
				hint={`${mine.length}`}
				action={
					canDeclare ? (
						<DropdownMenu>
							<DropdownMenuTrigger asChild>
								<Button
									size="sm"
									variant="ghost"
									className="h-6 px-1.5 text-xs"
									title={`Link ${selection.name} to a type in another model`}
								>
									<Plus className="h-3.5 w-3.5" /> add
								</Button>
							</DropdownMenuTrigger>
							<DropdownMenuContent align="end">
								<DropdownMenuItem onClick={() => setDeclaring("anchor")}>
									Anchor — same entity, matched on a property
								</DropdownMenuItem>
								<DropdownMenuItem onClick={() => setDeclaring("relationship")}>
									Relationship — an edge type, records from a dataset
								</DropdownMenuItem>
							</DropdownMenuContent>
						</DropdownMenu>
					) : undefined
				}
			>
				{mine.length === 0 ? (
					<p className="text-sm text-muted-foreground">
						{versionId
							? canDeclare
								? `Nothing linked. ${selection.name} can be anchored to a type in another published model — both nodes stay, nothing merges — or given an edge type to one.`
								: "Nothing linked. Select a node type to link it to another published model."
							: "Links bind published versions. Publish this model first (ST8)."}
					</p>
				) : (
					mine.map((link: ModelLink) => (
						<WorkRow
							key={link.id}
							tone={link.kind === "anchor" ? "info" : "muted"}
							title={`${link.source_model ?? "?"}.${link.source_type} ${
								link.kind === "anchor" ? "≡" : `-[${link.edge_type}]->`
							} ${link.target_model ?? "?"}.${link.target_type}`}
							subtitle={
								link.kind === "anchor"
									? `on ${link.identity_property} · ${link.identity_match}`
									: link.description || "records arrive in a dataset"
							}
							status={link.kind}
							actions={
								<Button
									variant="ghost"
									size="icon-xs"
									title="Remove this link — the union stops spanning that pair"
									onClick={() => remove.mutate(link.id)}
								>
									<Trash2 />
								</Button>
							}
						/>
					))
				)}
				{onOpenGlobalModel ? (
					<button
						type="button"
						onClick={onOpenGlobalModel}
						className="mt-1 text-meta text-primary hover:underline"
					>
						Open the global model
					</button>
				) : null}
			</PanelSection>

			<DeclareLinkDialog
				kind={declaring}
				username={username}
				graphSlug={graphSlug}
				sourceKey={sourceKey}
				onClose={() => setDeclaring(null)}
			/>
		</>
	);
}
