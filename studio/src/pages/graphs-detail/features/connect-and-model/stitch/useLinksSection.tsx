import {
	useModelLinksQuery,
	useRemoveLinkMutation,
} from "@/hooks/queries/useModels";
import type { ModelSelection } from "@/pages/graphs-detail/features/connect-and-model/model/types";
import { DeclareLinkDialog } from "@/pages/graphs-detail/features/connect-and-model/stitch/components/DeclareLinkDialog";
import { SectionTitle } from "@/pages/graphs-detail/shared/SectionTitle";
import { WorkRow } from "@/pages/graphs-detail/shared/WorkRow";
import type { LinkKind, ModelLink } from "@/types/models";
import { Button, type PanelStackSection } from "@invana/ui";
import { Link2, Plus, Trash2 } from "lucide-react";
import { type ReactNode, useState } from "react";

/**
 * One model's links, as a drawer in the Model panel's stack, and the dialog
 * that declares another (stitch-models.md ST12).
 *
 * A link joins **two** models, so this lists every link that touches the one on
 * screen — from either side — rather than pretending the model owns them (ST10).
 * What the model *does* own is the starting point: `add` is offered only while
 * a node type is selected, and the dialog opens with that type already filled in
 * as the source (ST1 — declared, never inferred, and never re-asked).
 *
 * **Both kinds are declared from here** (ST11). An anchor and a relationship
 * link start from the same selected type and differ only in what the dialog
 * then asks for — an identity property, or an edge type and its dataset — so
 * `add` names the two rather than sending one of them somewhere else. In the
 * stack that is the drawer header's own `menuItems`, which is what ST11 always
 * described and now is natively.
 *
 * Returned rather than rendered, because a `PanelStack` section is data. The
 * model places `section` in its stack and `dialog` beside it; stitch keeps the
 * declare state, so the seam stays one-way (`model → stitch`).
 */
export function useLinksSection({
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
}): { section: PanelStackSection; dialog: ReactNode } {
	const [declaring, setDeclaring] = useState<LinkKind | null>(null);
	const links = useModelLinksQuery(username, graphSlug);
	const remove = useRemoveLinkMutation(username, graphSlug);

	// Both directions. `Article ≡ Stock` is the same fact whether you are looking
	// at the news model or the market one (ST10).
	const mine = (links.data ?? []).filter(
		(l: ModelLink) =>
			l.source_version_id === versionId || l.target_version_id === versionId,
	);

	const canDeclare =
		!!versionId && selection?.kind === "node_type" && !!selection.name;
	const sourceKey = canDeclare ? `${versionId}::${selection.name}` : undefined;

	const section: PanelStackSection = {
		id: "links",
		icon: Link2,
		title: <SectionTitle count={mine.length}>Links</SectionTitle>,
		defaultCollapsed: true,
		headerActions: canDeclare
			? [
					{
						key: "declare",
						name: `Link ${selection.name} to a type in another model`,
						icon: Plus,
						menuItems: [
							{
								id: "anchor",
								label: "Anchor — same entity, matched on a property",
								onSelect: () => setDeclaring("anchor"),
							},
							{
								id: "relationship",
								label: "Relationship — an edge type, records from a dataset",
								onSelect: () => setDeclaring("relationship"),
							},
						],
					},
				]
			: undefined,
		content: (
			<div className="px-3 pb-2.5">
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
			</div>
		),
	};

	const dialog = (
		<DeclareLinkDialog
			kind={declaring}
			username={username}
			graphSlug={graphSlug}
			sourceKey={sourceKey}
			onClose={() => setDeclaring(null)}
		/>
	);

	return { section, dialog };
}
