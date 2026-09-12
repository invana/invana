import { ConfirmDialog } from "@/components/ConfirmDialog";
import {
	useCommitStitchesMutation,
	useDiscardStitchesMutation,
	useModelLinksQuery,
	useRemoveLinkMutation,
} from "@/hooks/queries/useModels";
import type { ModelSelection } from "@/pages/graphs-detail/features/connect-and-model/model/types";
import { DeclareStitchDialog } from "@/pages/graphs-detail/features/connect-and-model/stitch/components/DeclareStitchDialog";
import { SectionTitle } from "@/pages/graphs-detail/shared/SectionTitle";
import { WorkRow } from "@/pages/graphs-detail/shared/WorkRow";
import type { LinkKind, ModelLink } from "@/types/models";
import { Button, type PanelStackSection } from "@invana/ui";
import { Check, Link2, Plus, Trash2, Undo2 } from "lucide-react";
import { type ReactNode, useState } from "react";

/**
 * One model's stitches, as a drawer in the Model panel's stack, and the dialog
 * that declares another (stitch-models.md ST12).
 *
 * The surface is **Stitches**; the record is a link (ST13). A person stitches
 * two models together, and `model_links` is what the engine stores once they
 * have — so the drawer, its header and its copy say stitch, while the wire
 * format, the routes and the events keep saying link.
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
export function useStitchesSection({
	username,
	graphSlug,
	versionId,
	selection,
	onOpenGlobalModel,
	scope = "model",
}: {
	username: string;
	graphSlug: string;
	/** The published version whose types can be linked. Drafts cannot (ST8). */
	versionId: string | null;
	selection: ModelSelection | null;
	onOpenGlobalModel?: () => void;
	/**
	 * `model` (the default) lists the stitches touching `versionId` — one
	 * model's view of them. `graph` lists every stitch in the Graph, which is
	 * what the *All models* panel wants: there is no model selected there, and
	 * the staged set is the Graph's anyway (ST21, ST22).
	 */
	scope?: "model" | "graph";
}): { section: PanelStackSection; dialog: ReactNode } {
	const [declaring, setDeclaring] = useState<LinkKind | null>(null);
	// Removing is immediate once confirmed — a stitch being withdrawn has
	// nothing to preview — so the confirm is where the consequence is stated.
	const [removing, setRemoving] = useState<ModelLink | null>(null);
	const links = useModelLinksQuery(username, graphSlug);
	const remove = useRemoveLinkMutation(username, graphSlug);
	const commit = useCommitStitchesMutation(username, graphSlug);
	const discard = useDiscardStitchesMutation(username, graphSlug);

	// Both directions. `Article ≡ Stock` is the same fact whether you are looking
	// at the news model or the market one (ST10).
	const touching =
		scope === "graph"
			? (links.data ?? [])
			: (links.data ?? []).filter(
					(l: ModelLink) =>
						l.source_version_id === versionId ||
						l.target_version_id === versionId,
				);
	// Staged first, as every type list already sorts them (model-editor.md ME5):
	// what is about to land reads before what already has.
	const mine = [
		...touching.filter((l) => l.status === "staged"),
		...touching.filter((l) => l.status !== "staged"),
	];
	// The staged set is the Graph's, not this model's — committing flips every
	// staged stitch in one action (ST21), so the count that drives the control
	// is the whole set rather than the slice on screen.
	const stagedCount = (links.data ?? []).filter(
		(l: ModelLink) => l.status === "staged",
	).length;

	// A selection prefills the source; it is not what makes declaring possible.
	// The dialog asks for both ends, so the only real precondition is that this
	// Graph has something published to bind to (ST8).
	const hasPublished =
		scope === "graph" ? (links.data ?? []).length > 0 || true : !!versionId;
	const prefilled =
		!!versionId && selection?.kind === "node_type" && !!selection.name;
	const canDeclare = hasPublished;
	const sourceKey = prefilled ? `${versionId}::${selection.name}` : undefined;

	const section: PanelStackSection = {
		id: "stitches",
		icon: Link2,
		title: <SectionTitle count={mine.length}>Stitches</SectionTitle>,
		defaultCollapsed: true,
		headerActions: [
			...(stagedCount > 0
				? [
						{
							key: "commit",
							name: `Commit ${stagedCount} staged ${stagedCount === 1 ? "stitch" : "stitches"} — the union spans them from then on`,
							icon: Check,
							onClick: () => commit.mutate(undefined as never),
						},
						{
							key: "discard",
							name: "Discard the staged stitches — they were never in the union, so nothing is put back",
							icon: Undo2,
							onClick: () => discard.mutate(undefined),
						},
					]
				: []),
			...(canDeclare
				? [
						{
							key: "declare",
							name: prefilled
								? `Stitch ${selection?.name} to a type in another model`
								: "Declare a stitch between two published models",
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
				: []),
		],
		content: (
			<div className="px-3 pb-2.5">
				{mine.length === 0 ? (
					<div className="flex flex-col items-start gap-2">
						<p className="text-sm text-muted-foreground">
							{!versionId && scope !== "graph"
								? "A stitch binds published versions. Publish this model first (ST8)."
								: prefilled
									? `No stitches. ${selection?.name} can be anchored to a type in another published model — both nodes stay, nothing merges — or given an edge type to one.`
									: "No stitches. Two models meet only where somebody says they meet — pick a type on each side, and the count of what resolves comes back before anything is declared."}
						</p>
						{canDeclare ? (
							<Button
								size="xs"
								variant="outline"
								onClick={() => setDeclaring("anchor")}
							>
								<Plus />
								Declare a stitch
							</Button>
						) : null}
					</div>
				) : (
					mine.map((link: ModelLink) => (
						<WorkRow
							key={link.id}
							tone={
								link.status === "staged"
									? "warning"
									: link.kind === "anchor"
										? "info"
										: "muted"
							}
							title={`${link.source_model ?? "?"}.${link.source_type} ${
								link.kind === "anchor" ? "≡" : `-[${link.edge_type}]->`
							} ${link.target_model ?? "?"}.${link.target_type}`}
							subtitle={
								link.kind === "anchor"
									? `on ${link.identity_property} · ${link.identity_match}${
											link.status === "staged" ? " · not in the union yet" : ""
										}`
									: `${link.description || "records arrive in a dataset"}${
											link.status === "staged" ? " · not in the union yet" : ""
										}`
							}
							status={link.status === "staged" ? "staged" : link.kind}
							actions={
								<Button
									variant="ghost"
									size="icon-xs"
									title="Remove this stitch — the union stops spanning that pair"
									onClick={() => setRemoving(link)}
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

	const stitchLabel = (link: ModelLink) =>
		`${link.source_model ?? "?"}.${link.source_type} ${
			link.kind === "anchor" ? "≡" : `-[${link.edge_type}]->`
		} ${link.target_model ?? "?"}.${link.target_type}`;

	const dialog = (
		<>
			<ConfirmDialog
				open={removing !== null}
				destructive
				title="Remove this stitch?"
				confirmLabel="Remove the stitch"
				description={
					removing ? (
						<span className="flex flex-col gap-2">
							<span className="font-mono text-foreground text-xs">
								{stitchLabel(removing)}
							</span>
							<span>
								The union stops spanning that pair. A question that crossed it
								will no longer resolve, and will say so rather than answering
								from one side.
							</span>
							<span>
								Both node types stay, both models stay, and every record on
								either side stays — an anchor links, so nothing was merged and
								nothing is lost by unlinking.
							</span>
						</span>
					) : null
				}
				onConfirm={() => {
					if (removing) remove.mutate(removing.id);
					setRemoving(null);
				}}
				onOpenChange={(open) => {
					if (!open) setRemoving(null);
				}}
			/>
			<DeclareStitchDialog
				kind={declaring}
				username={username}
				graphSlug={graphSlug}
				sourceKey={sourceKey}
				onClose={() => setDeclaring(null)}
			/>
		</>
	);

	return { section, dialog };
}
