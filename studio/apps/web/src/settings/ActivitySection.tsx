/**
 * Settings › Activity: the person's own events, one list from `GET /api/access/events` (sign-ins, changes and tool
 * calls), and their conversations as the second tab. The old keys `audit` and `calls` open the events list;
 * `calls/<connection id>` still opens that connection's tool calls, and `conversations` its own tab.
 */
import { SectionHeader, SegmentedControl } from "@invana/ui";
import { AuditSection } from "@/audit/AuditSection";
import { CallsSection } from "@/calls/CallsSection";
import { ConversationsSection } from "@/conversations/ConversationsSection";

const VIEWS: { value: "events" | "conversations"; label: string }[] = [
	{ value: "events", label: "Events" },
	{ value: "conversations", label: "Conversations" },
];

/** `section` is the `?settings=` key; `go` moves it. `activity` itself reads as the sign-ins and changes. */
export function ActivitySection({
	section,
	path = [],
	go,
}: {
	section: string;
	path?: string[];
	go: (path: string) => void;
}) {
	const drill = section === "calls" && path.length > 0;
	const view = section === "conversations" ? "conversations" : "events";
	return (
		<div className="flex flex-col gap-4">
			<SectionHeader title="Activity" />
			<SegmentedControl
				size="sm"
				aria-label="Activity"
				options={VIEWS}
				value={view}
				onValueChange={(v) => go(v === "events" ? "activity" : v)}
			/>
			{view === "events" && !drill && <AuditSection header={false} />}
			{drill && <CallsSection header={false} />}
			{view === "conversations" && <ConversationsSection header={false} />}
		</div>
	);
}
