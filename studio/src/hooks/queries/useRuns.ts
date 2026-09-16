/**
 * The runs journal — **everything that executed**, not everything imported.
 *
 * [SR23](docs/for-developers/modules/operate/features/see-what-ran.md): *an
 * import, a chat ask, a stitch commit, a provider ping and a canvas expansion
 * are all TaskRuns … the journal is filtered, not selective.* The drawer used
 * to read `…/imports` alone, so a question answered end to end left no trace
 * anywhere a reader could find it — *what ran* had two answers, and only one
 * of them was on screen.
 *
 * Until M3 merges `thinkings` into `task_runs` there are two endpoints, so the
 * merge happens here: the import journal, plus every run that is **not** an
 * import's own. An import already opens a thinking and the run detail reads its
 * steps for the Gantt, so listing both unfiltered would show every load twice —
 * once by its dataset and once by its plan.
 */

import { useImportRunsQuery } from "@/hooks/queries/useDatasets";
import { thinkingsApi } from "@/services/api/thinkings";
import type { ImportRunSummary, JobStatus } from "@/types/datasets";
import type { ThinkingSummary } from "@/types/work";
import { useQuery } from "@tanstack/react-query";

/** What a journal row is, whatever kind of work produced it. */
export type RunKind = "import" | "ask";

export interface RunRow {
	id: string;
	kind: RunKind;
	/** What the run acted on — a dataset, or the plan that answered. */
	title: string;
	status: string;
	startedAt: string | null;
	/** The import row behind this run, when there is one. */
	importRun?: ImportRunSummary;
	/** The thinking behind this run — every run has one; only asks list by it. */
	thinking?: ThinkingSummary;
}

const LIVE = ["queued", "running"];

/** A plan reads better than an id: `nl-single@1` beats `template:nl-single@1`. */
function askTitle(t: ThinkingSummary): string {
	if (t.task_title) return t.task_title;
	const source = t.plan_source ?? "";
	if (source.startsWith("template:")) return source.slice("template:".length);
	if (source === "generated") return `${t.workflow_key} · planned`;
	return t.workflow_key;
}

/**
 * Both journals as one list, newest first.
 *
 * `status` narrows the import side server-side and the ask side here — the two
 * endpoints do not share a filter vocabulary yet, and a row the reader filtered
 * out of one half must not survive in the other.
 */
export function useRunsJournalQuery(
	username?: string,
	graphSlug?: string,
	{ status }: { status?: JobStatus | null } = {},
) {
	const imports = useImportRunsQuery(
		username,
		graphSlug,
		status ? { status } : {},
	);
	const asks = useQuery({
		queryKey: ["thinkings", username, graphSlug, "journal"] as const,
		queryFn: () =>
			thinkingsApi.list(username as string, graphSlug as string, { limit: 50 }),
		enabled: !!username && !!graphSlug,
	});

	const importRuns = imports.data?.runs ?? [];
	// An import's own thinking is already on screen as the import row.
	const claimed = new Set(
		importRuns.map((r) => r.thinking_id).filter(Boolean) as string[],
	);

	const rows: RunRow[] = [
		...importRuns.map((run) => ({
			id: run.id,
			kind: "import" as const,
			title: run.dataset_name ?? "dataset removed",
			status: run.status,
			startedAt: run.started_at ?? run.created_at ?? null,
			importRun: run,
		})),
		...(asks.data?.items ?? [])
			.filter((t) => !claimed.has(t.id))
			.filter((t) => !status || t.status === status)
			.map((t) => ({
				id: t.id,
				kind: "ask" as const,
				title: askTitle(t),
				status: t.status,
				startedAt: t.queued_at,
				thinking: t,
			})),
	].sort((a, b) => (b.startedAt ?? "").localeCompare(a.startedAt ?? ""));

	return {
		rows,
		isLoading: imports.isLoading || asks.isLoading,
		live: rows.filter((r) => LIVE.includes(r.status)).length,
	};
}
