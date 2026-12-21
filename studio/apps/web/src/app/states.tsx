/**
 * The states every page shares, one component each, in one wording.
 *
 * | State | Component |
 * |---|---|
 * | loading | `Loading`: a centred spinner and a visible "Loading…" |
 * | error | `ErrorAlert`: the engine's `detail` and its reference, never read as empty; a call with no answer says what the engine's health says |
 * | not found | `NotFound`: "{Thing} isn't here. It may have been deleted." and a link back |
 * | empty | the kit's `EmptyState` (title, one sentence, the action) |
 * | refused | a disabled control carries its reason, in a tooltip or a sentence beside it |
 */

import {
	Alert,
	AlertDescription,
	AlertTitle,
	Button,
	Spinner,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { CircleAlert } from "lucide-react";
import { Link } from "react-router";
import { useNoAnswerLine } from "./Disconnected";

export function Loading({ label = "Loading…" }: { label?: string }) {
	return (
		<div
			role="status"
			className="flex h-full min-h-32 flex-col items-center justify-center gap-2 p-6 text-muted-foreground"
		>
			<Spinner />
			<span>{label}</span>
		</div>
	);
}

export function ErrorAlert({
	error,
	title = "That didn't load",
	onRetry,
}: {
	error: unknown;
	title?: string;
	onRetry?: () => void;
}) {
	const noAnswer = useNoAnswerLine(error);
	return (
		<Alert variant="destructive" role="alert">
			<CircleAlert className="size-4" />
			<AlertTitle>{title}</AlertTitle>
			<AlertDescription>
				{noAnswer ?? problemMessage(error)}
				{onRetry && (
					<Button
						variant="outline"
						size="sm"
						className="ml-2"
						onClick={onRetry}
					>
						Try again
					</Button>
				)}
			</AlertDescription>
		</Alert>
	);
}

export function NotFound({
	thing,
	backTo,
	backLabel,
}: {
	/** What is missing, capitalised: "Board", "World", "Graph". */
	thing: string;
	backTo: string;
	backLabel: string;
}) {
	return (
		<div className="flex flex-col items-center justify-center gap-2 p-6 text-center">
			<h3 className="font-medium">{thing} isn't here.</h3>
			<p className="text-muted-foreground">It may have been deleted.</p>
			<Button asChild variant="outline" size="sm">
				<Link to={backTo}>{backLabel}</Link>
			</Button>
		</div>
	);
}
