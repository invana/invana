/**
 * One status vocabulary across Tasks, Agents and steps.
 *
 * The distinction that matters and is easy to lose: **`review` is not done, and
 * `cannot_answer` is not a failure.** A task in review is waiting on a human,
 * which is the governance seam working, not a problem; an outcome the graph
 * cannot support is a legitimate answer (promise #4). Colouring either of them
 * red would make the board lie about what needs attention.
 */

export type Tone = "muted" | "primary" | "warning" | "danger" | "success";

const TASK_TONES: Record<string, Tone> = {
	open: "muted",
	assigned: "muted",
	in_progress: "primary",
	// Waiting on a person — the board should draw the eye, not the alarm.
	needs_input: "warning",
	blocked: "warning",
	// A result is posted and a human owes an answer. Not done, not wrong.
	review: "primary",
	done: "success",
	failed: "danger",
	cancelled: "muted",
};

const AGENT_TONES: Record<string, Tone> = {
	active: "success",
	paused: "warning",
	retired: "muted",
};

const STEP_TONES: Record<string, Tone> = {
	queued: "muted",
	running: "primary",
	needs_input: "warning",
	succeeded: "success",
	failed: "danger",
	stopped: "muted",
};

export const taskTone = (status: string): Tone => TASK_TONES[status] ?? "muted";
export const agentTone = (status: string): Tone =>
	AGENT_TONES[status] ?? "muted";
export const stepTone = (status: string): Tone => STEP_TONES[status] ?? "muted";

/** The words the UI shows. `in_progress` is never printed with an underscore. */
export const humanStatus = (status: string): string =>
	status.replace(/_/g, " ");

/** Verify's verdict, as the badge reads it (docs/for-developers/modules/agents/spec.md). */
export const verdictLabel = (served: string | null | undefined): string =>
	({ yes: "served", partial: "partial", no: "not served" })[served ?? ""] ?? "";

export const verdictTone = (served: string | null | undefined): Tone =>
	(({ yes: "success", partial: "warning", no: "danger" })[
		served ?? ""
	] as Tone) ?? "muted";
