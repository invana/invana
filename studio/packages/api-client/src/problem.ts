/**
 * The engine's error body (RFC 9457 problem+json), and how Studio words it.
 *
 * A failure the user can act on, such as a wrong password, shows the engine's
 * `detail`; so does any conflict (409), as an extension's refusal is worded
 * for the user whatever its code. Anything else shows a generic line with the `request_id`, so a
 * report can be matched to the engine's logs.
 */
export interface Problem {
	type: string;
	title: string;
	status: number;
	detail: string;
	code: string;
	request_id: string;
}

const USER_FACING = new Set([
	"not_authenticated",
	"permission_denied",
	"not_found",
	"conflict",
	"validation_failed",
	"source_unavailable",
	"source_refused",
	"version.invalid",
	"version.not_draft",
	"version.nothing_staged",
	"publish.change_failed",
	"publish.precheck_failed",
	"world.invalid",
	"guardrail.invalid",
	"password_change_required",
	"username_taken",
	"email_taken",
	"username_rename_limit",
	"auth.reauth_required",
]);

/** Families whose every code is worded for the user: a board's spec check, a plan's issues, an agent's and a policy's. */
const USER_FACING_FAMILIES = ["board.", "plan.", "agent.", "policy."];

function isProblem(value: unknown): value is Problem {
	return (
		typeof value === "object" &&
		value !== null &&
		"code" in value &&
		"detail" in value
	);
}

/** The engine's body, also from inside an error that carries it as `problem`. */
function bodyOf(error: unknown): unknown {
	return typeof error === "object" && error !== null && "problem" in error
		? error.problem
		: error;
}

/** The engine's problem a failure carries, with the refusal's `side` when it has one; undefined when it carries none. */
export function problemOf(
	failure: unknown,
): (Problem & { side?: string }) | undefined {
	const error = bodyOf(failure);
	return isProblem(error) ? error : undefined;
}

/** The sentence to show for an error body the engine returned, or an error that carries one. */
export function problemMessage(failure: unknown): string {
	const error = bodyOf(failure);
	if (
		isProblem(error) &&
		(USER_FACING.has(error.code) ||
			error.status === 409 ||
			USER_FACING_FAMILIES.some((f) => error.code.startsWith(f)))
	)
		return error.detail;
	const reference = isProblem(error) ? ` (reference ${error.request_id})` : "";
	return `Something went wrong${reference}. Try again.`;
}
