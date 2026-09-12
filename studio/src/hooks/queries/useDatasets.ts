import { datasetsApi, importsApi } from "@/services/api/datasets";
import type { ImportRunFilters, JobStatus } from "@/types/datasets";
import { useQuery } from "@tanstack/react-query";

// A run that has not finished is a run whose row is still changing. While one
// is in flight the journal repaints itself, so a person watching an import
// running from their terminal sees it land without reaching for refresh.
const LIVE: readonly JobStatus[] = ["queued", "running"];
const LIVE_POLL_MS = 2_000;

const root = (u: string, g: string) => ["datasets", u, g] as const;

export function useDatasetsQuery(username?: string, graphSlug?: string) {
	return useQuery({
		queryKey: root(username ?? "", graphSlug ?? ""),
		queryFn: () => datasetsApi.list(username as string, graphSlug as string),
		enabled: !!username && !!graphSlug,
	});
}

export function useDatasetJobsQuery(
	username?: string,
	graphSlug?: string,
	datasetId?: string,
) {
	return useQuery({
		queryKey: ["datasets", username, graphSlug, datasetId, "jobs"] as const,
		queryFn: () =>
			datasetsApi.jobs(
				username as string,
				graphSlug as string,
				datasetId as string,
			),
		enabled: !!username && !!graphSlug && !!datasetId,
	});
}

export function useImportJobQuery(
	username?: string,
	graphSlug?: string,
	datasetId?: string,
	jobId?: string,
) {
	return useQuery({
		queryKey: [
			"datasets",
			username,
			graphSlug,
			datasetId,
			"jobs",
			jobId,
		] as const,
		queryFn: () =>
			datasetsApi.job(
				username as string,
				graphSlug as string,
				datasetId as string,
				jobId as string,
			),
		enabled: !!username && !!graphSlug && !!datasetId && !!jobId,
	});
}

/** The run's rejections, grouped by reason (IW2). */
export function useImportReportQuery(
	username?: string,
	graphSlug?: string,
	datasetId?: string,
	jobId?: string,
) {
	return useQuery({
		queryKey: [
			"datasets",
			username,
			graphSlug,
			datasetId,
			"jobs",
			jobId,
			"report",
		] as const,
		queryFn: () =>
			datasetsApi.report(
				username as string,
				graphSlug as string,
				datasetId as string,
				jobId as string,
			),
		enabled: !!username && !!graphSlug && !!datasetId && !!jobId,
	});
}

/**
 * What one dataset record wrote (IW1).
 *
 * The other direction needs no request: a node carries `_inv_dataset_id`,
 * `_inv_record_id`, `_inv_file` and `_inv_job_id` on itself, so the inspector
 * reads them off the node it already has.
 */
export function useRecordProvenanceQuery(
	username?: string,
	graphSlug?: string,
	datasetId?: string,
	recordId?: string,
) {
	return useQuery({
		queryKey: [
			"datasets",
			username,
			graphSlug,
			datasetId,
			"records",
			recordId,
		] as const,
		queryFn: () =>
			datasetsApi.recordProvenance(
				username as string,
				graphSlug as string,
				datasetId as string,
				recordId as string,
			),
		enabled: !!username && !!graphSlug && !!datasetId && !!recordId,
	});
}

/**
 * The journal (IW7) — every run in the Graph, newest first.
 *
 * Graph-scoped, because the question after a load is *what happened*, and that
 * is one list in time order rather than a list per dataset.
 */
export function useImportRunsQuery(
	username?: string,
	graphSlug?: string,
	filters: ImportRunFilters = {},
) {
	return useQuery({
		queryKey: ["imports", username, graphSlug, filters] as const,
		queryFn: () =>
			importsApi.runs(username as string, graphSlug as string, filters),
		enabled: !!username && !!graphSlug,
		refetchInterval: (query) =>
			query.state.data?.runs.some((run) => LIVE.includes(run.status))
				? LIVE_POLL_MS
				: false,
	});
}

/** One run in full — its counts, who ran it, its report and its log (IW9). */
export function useImportRunQuery(
	username?: string,
	graphSlug?: string,
	runId?: string,
) {
	return useQuery({
		queryKey: ["imports", username, graphSlug, runId] as const,
		queryFn: () =>
			importsApi.run(username as string, graphSlug as string, runId as string),
		enabled: !!username && !!graphSlug && !!runId,
		refetchInterval: (query) =>
			query.state.data && LIVE.includes(query.state.data.status)
				? LIVE_POLL_MS
				: false,
	});
}

/** The same run's rejections, grouped by reason (IW2). */
export function useImportRunReportQuery(
	username?: string,
	graphSlug?: string,
	runId?: string,
) {
	return useQuery({
		queryKey: ["imports", username, graphSlug, runId, "report"] as const,
		queryFn: () =>
			importsApi.report(
				username as string,
				graphSlug as string,
				runId as string,
			),
		enabled: !!username && !!graphSlug && !!runId,
	});
}
