/**
 * The title of every page: an `h1` in `text-heading` with an optional lead line.
 *
 * The `h1` is the page's name, never the canvas toolbar's. The lead line holds counts from the
 * engine's numbers, worded with `count`; a page naming two scopes says which one it means.
 */
import type { ReactNode } from "react";

/** "1 node type", "12 node types": one wording of a count, for every page. */
export function count(n: number, noun: string, plural = `${noun}s`): string {
	return `${n} ${n === 1 ? noun : plural}`;
}

export function PageTitle({
	title,
	lead,
	actions,
}: {
	title: ReactNode;
	/** One line under the name: counts and scope, from the engine's numbers; a `div`, as it may hold badges. */
	lead?: ReactNode;
	/** The page's own actions, at the right. */
	actions?: ReactNode;
}) {
	return (
		<div className="flex items-start justify-between gap-3">
			<div className="min-w-0">
				<h1 className="truncate text-[22px] font-semibold">{title}</h1>
				{lead != null && lead !== "" && (
					<div className="text-muted-foreground">{lead}</div>
				)}
			</div>
			{actions && (
				<div className="flex shrink-0 items-center gap-2">{actions}</div>
			)}
		</div>
	);
}
