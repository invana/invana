import { request } from "@/services/api/client";
import type {
	DatasetResponse,
	DatasetSummary,
	ImportJobResponse,
	ImportJobSummary,
	ImportRunFilters,
	ImportRunPage,
	ImportRunResponse,
	RecordProvenance,
	ValidationReport,
} from "@/types/datasets";

function base(username: string, graphSlug: string): string {
	return `/api/v1/u/${username}/${graphSlug}/datasets`;
}

function imports(username: string, graphSlug: string): string {
	return `/api/v1/u/${username}/${graphSlug}/imports`;
}

export const datasetsApi = {
	list: (username: string, graphSlug: string) =>
		request<DatasetSummary[]>(base(username, graphSlug)),
	get: (username: string, graphSlug: string, id: string) =>
		request<DatasetResponse>(`${base(username, graphSlug)}/${id}`),
	jobs: (username: string, graphSlug: string, id: string) =>
		request<ImportJobSummary[]>(`${base(username, graphSlug)}/${id}/jobs`),
	job: (username: string, graphSlug: string, id: string, jobId: string) =>
		request<ImportJobResponse>(
			`${base(username, graphSlug)}/${id}/jobs/${jobId}`,
		),
	/** The run's rejections, grouped by reason (IW2). */
	report: (username: string, graphSlug: string, id: string, jobId: string) =>
		request<ValidationReport>(
			`${base(username, graphSlug)}/${id}/jobs/${jobId}/report`,
		),
	/** What one dataset record wrote into the graph (IW1). */
	recordProvenance: (
		username: string,
		graphSlug: string,
		id: string,
		recordId: string,
	) =>
		request<RecordProvenance>(
			`${base(username, graphSlug)}/${id}/records/${encodeURIComponent(recordId)}`,
		),
};

/**
 * The journal (IW7) — every run in the Graph, newest first.
 *
 * Graph-scoped rather than dataset-scoped: what a person wants after a load is
 * what happened, and that is one list in time order.
 */
export const importsApi = {
	runs: (
		username: string,
		graphSlug: string,
		filters: ImportRunFilters = {},
	) => {
		const q = new URLSearchParams();
		if (filters.status) q.set("status", filters.status);
		if (filters.dataset_id) q.set("dataset_id", filters.dataset_id);
		if (filters.limit) q.set("limit", String(filters.limit));
		if (filters.cursor) q.set("cursor", filters.cursor);
		const query = q.toString();
		return request<ImportRunPage>(
			`${imports(username, graphSlug)}${query ? `?${query}` : ""}`,
		);
	},
	/** One run in full — its counts, who ran it, its report and its log. */
	run: (username: string, graphSlug: string, runId: string) =>
		request<ImportRunResponse>(`${imports(username, graphSlug)}/${runId}`),
	report: (username: string, graphSlug: string, runId: string) =>
		request<ValidationReport>(
			`${imports(username, graphSlug)}/${runId}/report`,
		),
};
