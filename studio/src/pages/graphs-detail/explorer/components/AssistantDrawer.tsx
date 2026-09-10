/**
 * The assistant drawer — one assistant, on the right, with the selection in hand.
 *
 * The hi-fi settles what this is: **today's Sessions panel, moved**
 * (docs/for-developers/modules/explore/features/the-assistant-drawer.md). Nothing
 * inside it is redesigned — the panel already switches between the list and the
 * open thread, and the composer already names the bound agent. What changes is
 * where it lives and what it knows:
 *
 * - **It owns the right side.** Inspecting and asking stop competing for it: the
 *   drawer opens over the inspector, and the page behind stays usable (AD1).
 * - **The selection rides above the composer as a chip** (AD2), so the thing you
 *   are looking at is the thing you are asking about, named and removable.
 * - **Closing it never cancels** (AD4). The run belongs to the thread, not to the
 *   drawer, and reopening picks it up wherever it got to.
 * - **Answers land where you are working** (AD3): a subgraph emission draws onto
 *   the canvas behind, not into the drawer.
 */

import { cn } from "@invana/ui";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import type { QueryResultItem } from "../../../../types/query";

/** What the drawer is asking about, as the chip above the composer. */
export interface AssistantAttachment {
	id: string;
	label: string;
	kind: string;
}

/** The canvas selection, as an attachment — or nothing, which is fine (C1 seam). */
export function attachmentFor(
	selected: QueryResultItem | null,
): AssistantAttachment | null {
	if (!selected) return null;
	return {
		id: selected.id,
		label: selected.label || selected.id,
		kind: selected.type === "edge" ? "edge" : "node",
	};
}

export function AssistantDrawerShell({
	attachment,
	onRemoveAttachment,
	children,
}: {
	attachment: AssistantAttachment | null;
	onRemoveAttachment: () => void;
	/** The panel itself — the Sessions panel, which owns its own close control. */
	children: ReactNode;
}) {
	return (
		<div className="flex h-full min-h-0 flex-col">
			{attachment ? (
				<AttachmentChip attachment={attachment} onRemove={onRemoveAttachment} />
			) : null}
			<div className="min-h-0 flex-1">{children}</div>
		</div>
	);
}

/**
 * `Asking about obs_20260908_bpcl_01 · Observation`, with a remove.
 *
 * Visible and removable, both on purpose (AD2): an attachment that cannot be
 * seen is a hidden prompt, and one that cannot be removed makes the drawer
 * useless for the next question.
 */
function AttachmentChip({
	attachment,
	onRemove,
}: {
	attachment: AssistantAttachment;
	onRemove: () => void;
}) {
	return (
		<div className="flex shrink-0 items-center gap-1.5 border-b bg-muted/40 px-3 py-1.5 text-xs">
			<span className="text-muted-foreground">Asking about</span>
			<span className="min-w-0 flex-1 truncate font-medium">
				{attachment.label}
			</span>
			<span className="shrink-0 text-muted-foreground">{attachment.kind}</span>
			<button
				type="button"
				onClick={onRemove}
				title="Ask without it — the thread records that you did"
				className={cn("shrink-0 text-muted-foreground hover:text-foreground")}
			>
				<X className="h-3.5 w-3.5" />
			</button>
		</div>
	);
}
