/**
 * One group in the settings form (`Graph · settings` hi-fi).
 *
 * Settings is **two groups, both fields** — Info and Connection — and nothing
 * else (connect-a-database.md CD6). Rules, Skills and Datasets each have a page
 * of their own, so they are not settings; putting them here would make the word
 * mean "everything configurable", which is how a settings screen becomes a
 * junk drawer.
 *
 * Each group carries its own state chip on the right — `saved`, `tested`, `not
 * tested` — because the two groups do not save together: the graph's fields save
 * on their own, and a connection has to *pass a test* before it is allowed to
 * (CD2).
 */

import { cn } from "@invana/ui";
import { ChevronDown, ChevronRight } from "lucide-react";
import { type ReactNode, useState } from "react";

export type GroupState = "saved" | "tested" | "untested" | "unset";

const STATE_COPY: Record<GroupState, { label: string; tone: string }> = {
	saved: { label: "saved", tone: "text-muted-foreground" },
	tested: { label: "tested", tone: "text-success" },
	untested: { label: "not tested", tone: "text-warning" },
	unset: { label: "not set", tone: "text-muted-foreground" },
};

export function SettingsGroup({
	title,
	fieldCount,
	state,
	rule,
	defaultOpen = true,
	children,
}: {
	title: string;
	/** The hi-fi prints the field count beside the title. */
	fieldCount?: number;
	state?: GroupState;
	/** The one-line rule this group is governed by, under the title. */
	rule?: ReactNode;
	defaultOpen?: boolean;
	children: ReactNode;
}) {
	const [open, setOpen] = useState(defaultOpen);
	const chip = state ? STATE_COPY[state] : null;
	const Chevron = open ? ChevronDown : ChevronRight;

	return (
		<section className="border-b last:border-b-0">
			<button
				type="button"
				onClick={() => setOpen((v) => !v)}
				className="flex w-full items-center gap-2 px-1 py-2.5 text-left"
			>
				<Chevron className="h-4 w-4 shrink-0 text-muted-foreground" />
				<span className="font-medium">{title}</span>
				{fieldCount !== undefined ? (
					<span className="text-xs text-muted-foreground">{fieldCount}</span>
				) : null}
				{chip ? (
					<span className={cn("ml-auto text-xs", chip.tone)}>{chip.label}</span>
				) : null}
			</button>
			{open ? (
				<div className="space-y-4 px-1 pb-4">
					{rule ? (
						<p className="text-xs text-muted-foreground">{rule}</p>
					) : null}
					{children}
				</div>
			) : null}
		</section>
	);
}
