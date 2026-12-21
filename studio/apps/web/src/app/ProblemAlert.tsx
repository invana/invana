/**
 * An engine error where the person works, as `problems.ts` words its code: the kit's alert with the engine's words,
 * the code's tone, and only the fixes this place can make.
 *
 *     {publish.isError && <ProblemAlert error={publish.error} fixes={{ retry: () => publish.mutate(note) }} />}
 *
 * A failure that carries no engine problem, or a code the spec does not name, is the generic error with its
 * reference, as `problemMessage` words it; a call the engine never answered says what its health says (`useNoAnswerLine`).
 */
import { AlertBlock } from "@invana/blocks";
import { problemMessage, problemOf } from "@invana-studio/api-client";
import { useNoAnswerLine } from "./Disconnected";
import { type Fix, isKnown, problemAlert } from "./problems";

export function ProblemAlert({
	error,
	fixes = {},
}: {
	error: unknown;
	/** What each fix does here; a fix this place cannot make is not offered. */
	fixes?: Partial<Record<Fix, () => void>>;
}) {
	const problem = problemOf(error);
	const noAnswer = useNoAnswerLine(error);
	const spec =
		problem && isKnown(problem.code)
			? problemAlert(problem)
			: { tone: "error" as const, title: noAnswer ?? problemMessage(error) };
	const offered = spec.actions?.filter((a) => a.id in fixes);
	return (
		<AlertBlock
			spec={{ ...spec, actions: offered?.length ? offered : undefined }}
			onAction={(_, id) => fixes[id as Fix]?.()}
		/>
	);
}
