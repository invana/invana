// Imports — the journal, its runs, and the datasets behind them
// (docs/for-developers/modules/bring-data-in/features/inspect-what-landed.md, view-only).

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

/**
 * What kind of run left this row.
 *
 * `import` validated every record against a model and can be audited to the
 * record; `bulk` is `invana loader` — straight through the connector, no
 * validation, no report, no provenance. Both are runs a person triggered, so
 * both are in the journal; only one can be audited, and the row says which.
 */
export type RunKind = "import" | "bulk";

export interface ImportJobSummary {
	id: string;
	dataset_id: string | null;
	kind: RunKind;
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
	/** Who ran it, and the command it came from (BD10). */
	actor_id: string | null;
	actor_label: string | null;
	invocation: string | null;
}

/**
 * A row of the journal (IW7).
 *
 * The dataset is a facet of the run here, not the other way round: the journal
 * is one list across every dataset, so a row has to say which dataset and which
 * model version without being opened.
 */
export interface ImportRunSummary extends ImportJobSummary {
	dataset_name: string | null;
	model_name: string | null;
	model_version: string | null;
}

/** One run in full — the steps say what it did, the log says what it saw (IW9). */
export interface ImportRunResponse extends ImportRunSummary {
	report: {
		errors?: ReportError[];
		groups?: RejectionGroup[];
		fatal?: string;
	};
	logs: LogLine[];
}

export interface ImportRunPage {
	runs: ImportRunSummary[];
	/** Keyset, not an offset: runs arrive while a person is reading. */
	next_cursor: string | null;
}

export interface ImportRunFilters {
	status?: JobStatus;
	dataset_id?: string;
	limit?: number;
	cursor?: string;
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
	/**
	 * The Task this line belongs to — the same `task_key` the run's trace gives
	 * its steps, so a Gantt row and a log line say the same word for the same
	 * Task and picking the bar narrows the log to it ([SR15](../../docs/for-developers/modules/operate/features/see-what-ran.md)).
	 *
	 * `null` is a line that belongs to the run rather than to any one Task —
	 * `register`, `done`, and every line of a `bulk` load, which walks no plan.
	 */
	task_key: string | null;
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
