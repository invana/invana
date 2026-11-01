/**
 * A read's two seams, drawn the same way on every Fleet and Settings page:
 * the kit's spinner line while it is read, and the engine's own words in an
 * `EmptyState` when it refuses. Null once read.
 */
import { EmptyState, Spinner } from "@invana/ui";
import { CircleAlert } from "lucide-react";

export function ReadState({
	loading,
	error,
	what,
}: {
	loading: boolean;
	error: Error | null;
	/** What is being read — `the pools`, `the plugins`. */
	what: string;
}) {
	if (loading)
		return (
			<div className="flex items-center gap-2 text-muted-foreground">
				<Spinner />
				Reading {what}…
			</div>
		);
	if (!error) return null;
	return (
		<EmptyState
			icon={<CircleAlert className="size-6" />}
			title={`Could not read ${what}`}
			description={error.message}
		/>
	);
}
