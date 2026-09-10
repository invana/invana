import { request } from "@/services/api/client";
import type {
	DatasetResponse,
	DatasetSummary,
	ImportJobResponse,
	ImportJobSummary,
	RecordProvenance,
	ValidationReport,
} from "@/types/datasets";

function base(username: string, graphSlug: string): string {
	return `/api/v1/u/${username}/${graphSlug}/datasets`;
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
