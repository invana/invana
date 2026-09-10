/**
 * Where this element came from — dataset · file · record · job.
 *
 * Every element an import writes carries its source record on itself
 * (docs/for-developers/modules/bring-data-in/features/load-data.md LD4), so this
 * block needs no request: it reads `_inv_dataset_id`, `_inv_file`,
 * `_inv_record_id` and `_inv_job_id` off the node the inspector already has.
 *
 * That is the whole point of stamping them. "Where did this number come from"
 * ends at a record rather than at a shrug (IW1), and it ends there even when the
 * run that wrote it was months ago.
 *
 * A node with no stamps is not an error: it was written by `invana loader`, the
 * fast path, which produces no run and no provenance. The block says that rather
 * than showing an empty table.
 */

import { FileText } from "lucide-react";

const KEYS = {
	dataset: "_inv_dataset_id",
	record: "_inv_record_id",
	job: "_inv_job_id",
	file: "_inv_file",
} as const;

export interface Provenance {
	datasetId: string;
	recordId: string;
	jobId: string | null;
	file: string | null;
}

/** Read the stamps off an element's properties, or null when it carries none. */
export function readProvenance(
	properties: Record<string, unknown> | undefined,
): Provenance | null {
	if (!properties) return null;
	const datasetId = properties[KEYS.dataset];
	const recordId = properties[KEYS.record];
	if (typeof datasetId !== "string" || typeof recordId !== "string")
		return null;
	return {
		datasetId,
		recordId,
		jobId:
			typeof properties[KEYS.job] === "string"
				? (properties[KEYS.job] as string)
				: null,
		file:
			typeof properties[KEYS.file] === "string"
				? (properties[KEYS.file] as string)
				: null,
	};
}

/** The property keys provenance uses — hidden from the ordinary property list. */
export function isProvenanceKey(key: string): boolean {
	return key.startsWith("_inv_");
}

export function ProvenanceBlock({
	provenance,
	datasetName,
	onOpenDataset,
}: {
	provenance: Provenance | null;
	/** Resolved name, when the datasets list is to hand; the id otherwise. */
	datasetName?: string;
	onOpenDataset?: (datasetId: string) => void;
}) {
	if (!provenance) {
		return (
			<div>
				<p className="mb-1.5 text-muted-foreground">Provenance</p>
				<p className="text-muted-foreground italic">
					No source record. This was written by <code>invana loader</code>, the
					fast path — it produces no run and no provenance.
				</p>
			</div>
		);
	}

	const line = [
		datasetName ?? provenance.datasetId,
		provenance.file,
		`record #${provenance.recordId}`,
	]
		.filter(Boolean)
		.join(" · ");

	return (
		<div>
			<p className="mb-1.5 text-muted-foreground">Provenance</p>
			<button
				type="button"
				disabled={!onOpenDataset}
				onClick={() => onOpenDataset?.(provenance.datasetId)}
				className="flex w-full items-start gap-2 text-left"
			>
				<FileText className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
				<span className="min-w-0">
					<span className="block break-all font-mono text-foreground">
						{line}
					</span>
					{provenance.jobId ? (
						<span className="block font-mono text-[10px] text-muted-foreground">
							job {provenance.jobId.slice(0, 8)}
						</span>
					) : null}
				</span>
			</button>
		</div>
	);
}
