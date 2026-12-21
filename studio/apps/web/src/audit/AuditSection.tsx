/**
 * Settings › Activity › Events: every event of the person's own, newest first, a
 * page at a time from the engine: sign-ins, key and connection changes, what they
 * accepted, and their tool calls, in one list.
 * It is the access record filtered to them, never the install's. The table is
 * `AuditTable`, read from `GET /api/access/events`.
 */

import { SectionHeader } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { api } from "@/app/session";
import { type AuditQuery, AuditTable } from "./AuditTable";

export { ACTIONS, muted, time } from "./AuditTable";

/** One page of the signed-in person's own events. */
async function ownEvents(query: AuditQuery, signal: AbortSignal) {
	const { data, error } = await api.GET("/api/access/events", {
		params: { query },
		signal,
	});
	if (error || !data) throw new Error(problemMessage(error));
	return data;
}

/** `header`: off when Settings › Activity draws the one header above its switch. */
export function AuditSection({ header = true }: { header?: boolean }) {
	return (
		<div className="space-y-4">
			{header && <SectionHeader title="Events" />}
			<p className="text-muted-foreground">
				Your own events: sign-ins, key and connection changes, what you accepted
				and the tool calls you made, newest first.
			</p>
			<AuditTable load={ownEvents} />
		</div>
	);
}
