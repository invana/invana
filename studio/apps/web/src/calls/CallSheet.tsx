/**
 * One tool call in the right sheet: the kit's `ToolCallCard` over what the
 * engine keeps of it: who made it, where, what answered and why it was refused.
 * The arrows step through the listed calls; **Open the run** opens a call made
 * through the assistant in its conversation. Argument values are never kept.
 */

import {
	Button,
	Sheet,
	SheetContent,
	SheetDescription,
	SheetTitle,
	ToolCallCard,
	type ToolCallGroup,
	type ToolCallStatus,
} from "@invana/ui";
import { type components, problemMessage } from "@invana-studio/api-client";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { api } from "@/app/session";
import { shortMs } from "@/connections/status";
import { useSettingsRoute } from "@/settings/route";

type Detail = components["schemas"]["ToolCallDetail"];

const STATUS: Record<Detail["outcome"], ToolCallStatus> = {
	ok: "succeeded",
	failed: "failed",
	refused: "refused",
};

const NOTICE =
	"Only the names of the arguments are kept, never their values or the answer.";

const RULES: Record<string, string> = {
	tool_switch: "The tool's switch",
	world: "The World",
	llm_access: "The LLM's switch",
};

function useCall(id: string | null) {
	return useQuery({
		queryKey: ["tool-call", id],
		enabled: id !== null,
		queryFn: async () => {
			const { data, error } = await api.GET(
				"/api/access/tool-calls/{call_id}",
				{
					params: { path: { call_id: id as string } },
				},
			);
			if (error || !data) throw new Error(problemMessage(error));
			return data;
		},
	});
}

function groups(call: Detail): ToolCallGroup[] {
	const when = new Date(call.occurred_at);
	return [
		{
			title: "How it was called",
			facts: [
				{
					label: "Through",
					value:
						call.through === "assistant"
							? "The assistant"
							: "A route or the API",
				},
				...(call.llm ? [{ label: "LLM", value: call.llm }] : []),
				...(call.tokens_in !== null
					? [
							{
								label: "Tokens",
								value: `${call.tokens_in.toLocaleString()} in · ${(call.tokens_out ?? 0).toLocaleString()} out`,
							},
						]
					: []),
				{ label: "World", value: call.world?.name ?? "No World" },
			],
		},
		{
			title: "Connection and tool",
			facts: [
				{
					label: "Connection",
					value: [call.connection.name, call.connection.kind]
						.filter(Boolean)
						.join(" · "),
				},
				{ label: "Tool", value: call.tool ?? "—" },
			],
		},
		...(call.rule
			? [
					{
						title: "Why it was refused",
						facts: [
							{
								label: RULES[call.rule.kind] ?? call.rule.kind,
								value: call.rule.name ?? "—",
							},
						],
					},
				]
			: []),
		{
			title: "Timeline",
			facts: [
				{ label: "Received", value: when.toLocaleString() },
				{
					label: call.outcome === "refused" ? "Refused" : "Answered",
					value:
						call.duration_ms === null
							? "at once"
							: `+${shortMs(call.duration_ms)}`,
				},
			],
		},
	];
}

export function CallSheet({
	ids,
	selected,
	onSelect,
	onClose,
}: {
	/** The listed calls, in order, for the arrows. */
	ids: string[];
	selected: string | null;
	onSelect: (id: string) => void;
	onClose: () => void;
}) {
	const found = useCall(selected);
	const settings = useSettingsRoute();
	if (!selected) return null;
	const call = found.data;
	const at = ids.indexOf(selected);
	const step = (d: number) => {
		const next = ids[at + d];
		if (next) onSelect(next);
	};
	return (
		<Sheet open onOpenChange={(open) => !open && onClose()}>
			<SheetContent
				side="right"
				className="w-[620px] max-w-[90vw] gap-0 p-0 sm:max-w-[620px]"
			>
				<SheetTitle className="sr-only">
					{call?.tool ?? "A tool call"}
				</SheetTitle>
				<SheetDescription className="sr-only">
					One of your tool calls
				</SheetDescription>
				{call ? (
					<ToolCallCard
						tool={call.tool ?? "—"}
						status={STATUS[call.outcome]}
						subtitle={`${call.connection.name ?? "—"} · request ${call.request_id.slice(-8)}`}
						what={{
							title:
								call.outcome === "ok"
									? `${call.tool} ran`
									: `${call.outcome === "refused" ? "Refused" : "Failed"}`,
							text: call.error ?? undefined,
						}}
						groups={groups(call)}
						records={[
							{
								title: "Argument keys",
								code: true,
								body: call.argument_keys.length
									? call.argument_keys.join(", ")
									: "none",
							},
						]}
						notice={NOTICE}
						footer={
							<>
								{call.session_id && call.turn_n !== null && (
									<Button
										variant="outline"
										size="sm"
										onClick={() =>
											settings.go(
												`conversations/${call.session_id}/t${call.turn_n}.${call.step_n ?? 1}`,
											)
										}
									>
										Open the run
									</Button>
								)}
								{call.connection.id && (
									<Button
										variant="ghost"
										size="sm"
										onClick={() =>
											settings.go(`connections/${call.connection.id}`)
										}
									>
										Open {call.connection.name}
									</Button>
								)}
								<Button
									variant="ghost"
									size="sm"
									onClick={() =>
										void navigator.clipboard?.writeText(call.request_id)
									}
								>
									Copy request id
								</Button>
								<Button
									variant="ghost"
									size="sm"
									onClick={() =>
										void navigator.clipboard?.writeText(
											JSON.stringify(call, null, 2),
										)
									}
								>
									Copy as JSON
								</Button>
							</>
						}
						actions={
							<span className="mr-8 flex">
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
									disabled={at < 0 || at >= ids.length - 1}
									onClick={() => step(1)}
								>
									<ChevronRight size={14} />
								</Button>
							</span>
						}
					/>
				) : (
					<p className="p-4 text-muted-foreground">
						{found.isError ? "That call could not be read." : "Reading…"}
					</p>
				)}
			</SheetContent>
		</Sheet>
	);
}
