/**
 * Settings › Audit: the person's own security and change events, newest first, a
 * page at a time from the engine: sign-ins, key and connection changes, and what
 * they accepted.
 * It is the access record filtered to them, never the install's, and it holds no
 * tool calls: those are in Tool calls. The table is `AuditTable`, read from
 * `GET /api/access/audit`.
 */

import { SectionHeader } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { api } from "@/app/session";
import { type AuditQuery, AuditTable } from "./AuditTable";

export { ACTIONS, muted, time } from "./AuditTable";

/** One page of the signed-in person's own events. */
async function ownEvents(query: AuditQuery, signal: AbortSignal) {
	const { data, error } = await api.GET("/api/access/audit", {
		params: { query },
		signal,
	});
	if (error || !data) throw new Error(problemMessage(error));
	return data;
}

export function AuditSection() {
	return (
		<div className="space-y-4">
			<SectionHeader title="Audit" />
			<p className="text-muted-foreground">
				Your own security and change events: sign-ins, key and connection
				changes, and what you accepted, newest first. The calls you made are in
				Tool calls.
			</p>
			<AuditTable load={ownEvents} />
		</div>
	);
}
