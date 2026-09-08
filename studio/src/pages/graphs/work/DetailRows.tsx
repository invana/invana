/**
 * The selected-element detail grammar (docs/for-developers/modules/explore/features/selection-and-the-panel.md).
 *
 * Four of the six canvas kinds show a detail that is **a statement of fact**,
 * not a disabled form — and the whole difference is in the container, not in a
 * `disabled` attribute:
 *
 * | Device | Why |
 * |---|---|
 * | **No containers on values.** `${steps.translate_a.query}` is bare mono text on a labelled row | on the Agent page, *editable* values sit in bordered chips. Keeping the border for editability and dropping it here puts the affordance in the container, not in a greyed-out state |
 * | **Bordered elements are statuses, never inputs** | the badge grammar (`seeded` · `promoted` · `pinned`) is one nobody reads as a control |
 * | **Prose completes the row** — "runs first — required order" | the Plan tab's `when done` row is the precedent: a sentence, not a field |
 * | **A pin is attributed, not locked** | a lock icon on a greyed field says *you can't*; naming the owners says *this belongs somewhere else*, which is both true and navigable |
 *
 * The one place this grammar is deliberately *replaced* rather than extended is
 * an editable object (an agent's envelope) — keeping the two visibly distinct
 * is what stops a read-only detail from reading as broken (docs/for-developers/modules/explore/features/selection-and-the-panel.md).
 */

import { cn } from "@invana/ui";
import type { ReactNode } from "react";

export function DetailBlock({
	title,
	subtitle,
	children,
	className,
}: {
	title: ReactNode;
	subtitle?: ReactNode;
	children: ReactNode;
	className?: string;
}) {
	return (
		// `mt-auto` bottom-pins it: the detail is the same slot on every kind,
		// which is what lets one inspector render N shapes (docs/for-developers/modules/explore/features/selection-and-the-panel.md).
		<div className={cn("mt-auto border-t px-3 py-2.5", className)}>
			<div className="mb-2">
				<div className="text-base font-medium text-foreground">{title}</div>
				{subtitle ? (
					<div className="text-sm text-muted-foreground">{subtitle}</div>
				) : null}
			</div>
			<dl className="space-y-1.5">{children}</dl>
		</div>
	);
}

/** One labelled row. The value is bare — no box, because nothing here is a field. */
export function DetailRow({
	label,
	children,
	mono,
}: {
	label: string;
	children: ReactNode;
	mono?: boolean;
}) {
	if (children === null || children === undefined || children === "")
		return null;
	return (
		<div className="grid grid-cols-[110px_1fr] gap-2 text-sm">
			<dt className="text-muted-foreground">{label}</dt>
			<dd
				className={cn(
					"min-w-0 break-words text-foreground",
					mono && "font-mono text-sm",
				)}
			>
				{children}
			</dd>
		</div>
	);
}

/**
 * A sentence that completes the row rather than a value that fills a field.
 * `validate_a` *runs first — required order*.
 */
export function DetailProse({ children }: { children: ReactNode }) {
	return <span className="text-muted-foreground"> — {children}</span>;
}

/**
 * A status, and only ever a status. This is the sole bordered element in the
 * grammar, which is what keeps "bordered means editable" true everywhere else.
 */
export function DetailStatus({
	children,
	tone = "muted",
	className,
}: {
	children: ReactNode;
	tone?: "muted" | "neutral" | "primary" | "warning" | "danger" | "success";
	className?: string;
}) {
	// The hi-fi's badge, to the pixel: square (no radius — the one un-rounded
	// element in the app, which is exactly what makes it unmistakably *not* a
	// control), 11px/600, and a 15%-tint fill behind a 30%-alpha border. A tone
	// that carries no state — `assigned`, `seeded` — gets the outline only, so
	// tint always means "this status is doing something".
	const tones: Record<string, string> = {
		muted: "border-border text-muted-foreground",
		neutral: "border-border text-foreground",
		primary: "border-primary/25 bg-primary/15 text-primary",
		warning: "border-warning/30 bg-warning/15 text-warning",
		danger: "border-destructive/30 bg-destructive/15 text-destructive",
		success: "border-success/30 bg-success/15 text-success",
	};
	return (
		<span
			className={cn(
				"inline-flex items-center whitespace-nowrap border px-2.5 py-0.5 text-[11px] font-semibold leading-none",
				tones[tone],
				className,
			)}
		>
			{children}
		</span>
	);
}

/**
 * An agent chip. Plural by construction — which is the point: a pin lives on
 * one agent's envelope and a library entry is used by N, so the answer to
 * *whose* is a list, never a link to "the" agent (docs/for-developers/modules/explore/features/selection-and-the-panel.md, D4).
 */
export function AgentChipRow({
	agents,
	onOpen,
}: {
	agents: { id: string; name: string; status?: string }[];
	onOpen?: (id: string) => void;
}) {
	if (!agents.length) return null;
	return (
		<div className="flex flex-wrap gap-1">
			{agents.map((a) => (
				<button
					key={a.id}
					type="button"
					onClick={() => onOpen?.(a.id)}
					className={cn(
						"rounded-sm border border-border px-1.5 py-0.5 text-sm text-foreground",
						onOpen && "hover:border-primary/50 hover:text-primary",
						a.status === "retired" && "text-muted-foreground line-through",
					)}
					title={onOpen ? `Open ${a.name}` : a.name}
				>
					{a.name}
				</button>
			))}
		</div>
	);
}

/**
 * The empty state for the detail slot. Says what a click would do rather than
 * leaving a blank rectangle — on a read-only canvas, silence reads as broken.
 */
export function DetailPlaceholder({ hint }: { hint: string }) {
	return (
		<div className="mt-auto border-t px-3 py-3 text-sm text-muted-foreground">
			{hint}
		</div>
	);
}
