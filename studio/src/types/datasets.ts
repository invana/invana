// Datasets + import jobs (docs/for-developers/modules/bring-data-in/features/load-data.md, view-only).

export type JobStatus =
	| "queued"
	| "running"
	| "succeeded"
	| "failed"
	| "cancelled";

export interface RecordCounts {
	nodes?: Record<string, number>;
	edges?: Record<string, number>;
}

export interface ImportJobSummary {
	id: string;
	status: JobStatus;
	model_version_id: string | null;
	/** The thinking this run ran as — its trace is the step card an answer uses. */
	thinking_id: string | null;
	records_total: number;
	records_processed: number;
	error_count: number;
	warning_count: number;
	started_at: string | null;
	finished_at: string | null;
	created_at: string;
}

export interface ReportError {
	file?: string;
	record_index?: number;
	record_id?: string | null;
	field?: string;
	rule?: string;
	message?: string;
}

export interface LogLine {
	ts: string;
	level: string;
	stage: string;
	message: string;
}

export interface ImportJobResponse extends ImportJobSummary {
	report: {
		errors?: ReportError[];
		groups?: RejectionGroup[];
		fatal?: string;
	};
	logs: LogLine[];
}

/** Rejections grouped by reason — the count is the headline (IW2). */
export interface RejectionGroup {
	reason: string;
	count: number;
	files: Record<string, number>;
	samples: ReportError[];
}

export interface ValidationReport {
	job_id: string;
	status: JobStatus;
	model_version_id: string | null;
	records_total: number;
	records_processed: number;
	reported: number;
	groups: RejectionGroup[];
	fatal: string | null;
}

/** One node a dataset record wrote (IW1). */
export interface WrittenElement {
	kind: string;
	id: string | null;
	labels: string[];
	properties: Record<string, unknown>;
}

export interface RecordProvenance {
	dataset_id: string;
	record_id: string;
	job_id: string | null;
	elements: WrittenElement[];
}

export interface DatasetSummary {
	id: string;
	graph_id: string;
	model_id: string | null;
	name: string;
	description: string;
	record_counts: RecordCounts;
	/** What the counts were checked against — a count with no version is uncheckable. */
	model_name: string | null;
	model_version: string | null;
	storage_uri: string;
	last_job_id: string | null;
	latest_status: JobStatus | null;
	created_at: string;
	updated_at: string;
}

export interface DatasetResponse extends DatasetSummary {
	jobs: ImportJobSummary[];
}
