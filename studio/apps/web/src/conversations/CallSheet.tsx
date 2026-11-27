/**
 * One tool call of a conversation in the right sheet: the kit's `ToolCallCard`
 * over what the engine recorded for it. The arrows step through the
 * conversation's calls in the order they ran; Esc and the cross close.
 */

import {
	Button,
	Sheet,
	SheetContent,
	SheetDescription,
	SheetTitle,
	ToolCallCard,
	type ToolCallGroup,
	type ToolCallRecord,
	type ToolCallStatus,
} from "@invana/ui";
import { ChevronLeft, ChevronRight, Copy, X } from "lucide-react";
import { useState } from "react";
import type { ToolCall } from "@/assistant/queries";
import { count, took } from "./format";
import { callStatus, type PlacedCall, type Trace } from "./trace";

const NOTICE =
	"Secrets are masked before they are stored: keys, tokens and passwords show as ••••.";

function statusOf(call: ToolCall): ToolCallStatus {
	if (call.writes && call.outcome === "ok") return "proposed";
	const s = callStatus(call);
	return s === "refused" ? "refused" : s === "failed" ? "failed" : "succeeded";
}

function what(call: ToolCall) {
	if (call.outcome === "ok")
		return {
			title: call.result || `${call.name} ran`,
			text: call.summary,
			note: call.writes
				? "It laid out a change and wrote nothing: a step waits for a person to accept it."
				: undefined,
		};
	return {
		title: call.outcome,
		text: call.came_back,
		note: "The assistant acts as the person it works for, with their role and World, and no more.",
	};
}

function groupsOf(placed: PlacedCall, total: number): ToolCallGroup[] {
	const { call } = placed;
	return [
		{
			title: "In the conversation",
			facts: [
				{ label: "Turn", value: `${placed.turn} · “${placed.question}”` },
				{
					label: "Position",
					value: `Call ${placed.position} of ${total} · starts +${took(placed.startMs)} into the conversation`,
				},
			],
		},
		{
			title: "The call",
			facts: [
				...(call.connection
					? [{ label: "Connection", value: call.connection }]
					: []),
				{
					label: "Tool",
					value: `${call.name} · ${call.writes ? "proposes" : "reads"}`,
				},
				...(call.tokens_in !== undefined
					? [
							{
								label: "Tokens",
								value: `${call.tokens_in.toLocaleString()} in · ${(call.tokens_out ?? 0).toLocaleString()} out`,
							},
						]
					: []),
				{ label: "Took", value: took(call.took_ms) },
			],
		},
	];
}

function recordsOf(call: ToolCall, showAll: boolean, more: () => void) {
	const records: ToolCallRecord[] = [];
	const copy = (text: string) => (
		<Button
			variant="ghost"
			size="xs"
			onClick={() => void navigator.clipboard?.writeText(text)}
		>
			<Copy size={14} /> Copy
		</Button>
	);
	if (call.went_in)
		records.push({
			title: "Went in",
			code: true,
			body: call.went_in,
			copy: copy(call.went_in),
		});
	if (call.policy) records.push({ title: "Policy", body: call.policy });
	records.push({
		title: "Came back",
		code: true,
		body: call.came_back || call.outcome,
	});
	if (call.llm_saw) {
		const part =
			showAll || call.llm_saw.length <= 160
				? call.llm_saw
				: `${call.llm_saw.slice(0, 160)}…`;
		const kept = call.llm_chars ?? call.llm_saw.length;
		const cut = part.length < kept;
		records.push({
			title: "The LLM saw",
			code: true,
			body: part,
			note: cut
				? `${count(part.length)} of ${count(kept)} characters shown`
				: undefined,
			action: cut ? (
				<Button variant="link" size="xs" onClick={more}>
					Show all
				</Button>
			) : undefined,
		});
	}
	return records;
}

export function CallSheet({
	trace,
	selected,
	title,
	onSelect,
	onClose,
}: {
	trace: Trace;
	selected: string | null;
	/** The conversation's title, for the sheet's screen-reader name. */
	title: string;
	onSelect: (key: string) => void;
	onClose: () => void;
}) {
	const placed = selected ? trace.calls.get(selected) : undefined;
	const [all, setAll] = useState<string | null>(null);
	if (!selected || !placed) return null;
	const at = trace.order.indexOf(selected);
	const step = (d: number) => {
		const next = trace.order[at + d];
		if (next) onSelect(next);
	};
	const { call } = placed;
	return (
		<Sheet open onOpenChange={(open) => !open && onClose()}>
			<SheetContent
				side="right"
				className="w-[620px] max-w-[90vw] gap-0 p-0 sm:max-w-[620px]"
			>
				<SheetTitle className="sr-only">{call.name}</SheetTitle>
				<SheetDescription className="sr-only">
					A tool call in {title}
				</SheetDescription>
				<ToolCallCard
					tool={call.name}
					status={statusOf(call)}
					statusLabel={
						call.outcome !== "ok" ? `Failed · ${call.outcome}` : undefined
					}
					subtitle={`${title} · turn ${placed.turn}`}
					what={what(call)}
					groups={groupsOf(placed, trace.order.length)}
					records={recordsOf(call, all === selected, () => setAll(selected))}
					notice={NOTICE}
					actions={
						<>
							<Button
								variant="ghost"
								size="icon-sm"
								aria-label="Previous call"
								disabled={at <= 0}
								onClick={() => step(-1)}
							>
								<ChevronLeft size={14} />
							</Button>
							<Button
								variant="ghost"
								size="icon-sm"
								aria-label="Next call"
								disabled={at >= trace.order.length - 1}
								onClick={() => step(1)}
							>
								<ChevronRight size={14} />
							</Button>
							<Button
								variant="ghost"
								size="icon-sm"
								aria-label="Close"
								onClick={onClose}
							>
								<X size={14} />
							</Button>
						</>
					}
				/>
			</SheetContent>
		</Sheet>
	);
}
