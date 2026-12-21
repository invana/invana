/**
 * The title of every page: an `h1` in `text-heading` with an optional lead line.
 *
 * The `h1` is the page's name, never the canvas toolbar's. The lead line holds counts from the
 * engine's numbers, worded with `count`; a page naming two scopes says which one it means. A short
 * lead (scope and counts) sits on the title row with `inline`; a sentence goes under the title. While the engine
 * can't be reached, `Stale` sits after the badges.
 */
import type { ReactNode } from "react";
import { StaleBadge } from "./Disconnected";

/** "1 node type", "12 node types": one wording of a count, for every page. */
export function count(n: number, noun: string, plural = `${noun}s`): string {
	return `${n} ${n === 1 ? noun : plural}`;
}

export function PageTitle({
	title,
	badges,
	lead,
	inline = false,
	actions,
}: {
	title: ReactNode;
	/** Badges beside the name, such as a model's versions. */
	badges?: ReactNode;
	/** One line under the name: counts and scope, from the engine's numbers; a `div`, as it may hold badges. */
	lead?: ReactNode;
	/** The lead on the title row, after the badges, rather than under the title. */
	inline?: boolean;
	/** The page's own actions, at the right. */
	actions?: ReactNode;
}) {
	const hasLead = lead != null && lead !== "";
	return (
		<div className="flex items-start justify-between gap-3">
			<div className="min-w-0">
				<div className="flex min-w-0 flex-wrap items-center gap-2.5">
					<h1 className="truncate text-[22px] font-semibold">{title}</h1>
					{badges}
					<StaleBadge />
					{inline && hasLead && (
						<div className="min-w-0 truncate text-muted-foreground">{lead}</div>
					)}
				</div>
				{!inline && hasLead && (
					<div className="text-muted-foreground">{lead}</div>
				)}
			</div>
			{actions && (
				<div className="flex shrink-0 items-center gap-2">{actions}</div>
			)}
		</div>
	);
}
