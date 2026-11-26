/**
 * The assistant in the shell's right region: a header (the conversation's
 * title, History, a new conversation, the LLM picker, the Read only mark) over
 * the kit's `ChatSession`, whose spec Studio builds from the engine's turns.
 * History is one step back: it shows the kit's `ConversationList`, and a row or
 * New goes in again.
 *
 *     rightSection={assistant.open ? { content: <AssistantPanel /> } : undefined}
 *
 * Nothing the panel does changes the Graph: it asks, and a proposal waits for
 * the person to accept it. A proposal is drawn as the engine reads it now;
 * Accept, Reject and Accept all go through the engine as the person. Filters
 * open Records filtered, marked as the assistant's.
 */
import {
	ChatSession,
	type ChatSessionIcons,
	ConversationList,
} from "@invana/assistant";
import {
	Select,
	SelectContent,
	SelectGroup,
	SelectItem,
	SelectLabel,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import { Badge, Button, EmptyState } from "@invana/ui";
import {
	ArrowUp,
	ChartColumn,
	Copy,
	History,
	ListTree,
	Plus,
	Sparkles,
	Square,
	X,
} from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router";
import { explorePaths } from "@/explore/paths";
import { recordSearch } from "@/graphdata/RecordsPage";
import { modelPaths } from "@/model/paths";
import { useSettingsRoute } from "@/settings/route";
import { type LlmPick, nextLlm, useAssistant } from "./AssistantProvider";
import {
	type EngineStep,
	filtersKey,
	fromSaved,
	type LiveState,
	OPEN_SETTINGS,
	type PanelTurn,
	toSpec,
} from "./conversation";
import {
	type AssistantLlm,
	type Decision,
	type EngineBlock,
	type SessionDetail,
	useAssistantLlms,
	useAssistantSession,
	useAssistantSessions,
	useDecide,
	useEnsureAssistantLlms,
	useProposals,
} from "./queries";

const PLACEHOLDER = "Ask, or say what to change; I propose, you accept";

const ICONS: Partial<ChatSessionIcons> = {
	send: <ArrowUp />,
	stop: <Square />,
	copy: <Copy />,
	steps: <ListTree />,
	report: <ChartColumn />,
	history: <History />,
	newChat: <Plus />,
	close: <X />,
};

const pickKey = (p: { connection_id: string; llm: string }) =>
	`${p.connection_id}|${p.llm}`;

/** The LLMs by provider, with the session's own when it is no longer offered. */
function LlmPicker({
	llms,
	loading,
	value,
	onPick,
}: {
	llms: AssistantLlm[];
	loading: boolean;
	value: LlmPick | undefined;
	onPick: (pick: LlmPick) => void;
}) {
	const groups = new Map<string, AssistantLlm[]>();
	for (const l of llms)
		groups.set(l.connection, [...(groups.get(l.connection) ?? []), l]);
	const listed = value && llms.some((l) => pickKey(l) === pickKey(value));
	return (
		<Select
			value={value ? pickKey(value) : undefined}
			onValueChange={(key) => {
				const [connection_id, ...rest] = key.split("|");
				onPick({ connection_id, llm: rest.join("|") });
			}}
		>
			<SelectTrigger
				aria-label="LLM"
				className="h-control-sm min-w-0 flex-1 font-mono"
			>
				<SelectValue placeholder={loading ? "" : "No LLM in use"} />
			</SelectTrigger>
			<SelectContent>
				<SelectGroup>
					<SelectLabel className="max-w-72 whitespace-normal font-normal text-muted-foreground">
						LLMs in use that your role may use. One that takes no tools cannot
						run the assistant.
					</SelectLabel>
					{value && !listed ? (
						<SelectItem value={pickKey(value)} className="font-mono">
							{value.llm}
						</SelectItem>
					) : null}
				</SelectGroup>
				{[...groups].map(([provider, items]) => (
					<SelectGroup key={provider}>
						<SelectLabel>{provider}</SelectLabel>
						{items.map((l) => (
							<SelectItem
								key={pickKey(l)}
								value={pickKey(l)}
								disabled={!l.tools}
								className="font-mono"
							>
								{l.llm}
								<span className="ml-2 font-sans text-muted-foreground">
									{[l.default && "the default", l.tools ? "tools" : "no tools"]
										.filter(Boolean)
										.join(" · ")}
								</span>
							</SelectItem>
						))}
					</SelectGroup>
				))}
			</SelectContent>
		</Select>
	);
}

/**
 * The person's conversations in this Graph, one step back from the thread:
 * a row or New goes in again, as the thread's own History came here.
 */
function HistoryList({ graph }: { graph: string }) {
	const assistant = useAssistant();
	const sessions = useAssistantSessions(graph);
	const items = useMemo(
		() =>
			(sessions.data ?? []).map((s) => ({
				id: s.id,
				title: s.title || "Untitled",
				at: s.updated_at,
				meta: s.llm,
			})),
		[sessions.data],
	);
	return (
		<ConversationList
			items={items}
			activeId={assistant.sessionId}
			title={`Your conversations in ${graph}`}
			note="Only you see your conversations."
			icons={{ newChat: <Plus />, close: <X /> }}
			onClose={() => assistant.setOpen(false)}
			onEvent={(e) => {
				if (e.type === "new-conversation") assistant.openSession(null);
				if (e.type === "open-conversation") assistant.openSession(e.id);
			}}
		/>
	);
}

function Header({
	title,
	llms,
	loading,
	session,
}: {
	title: string;
	llms: AssistantLlm[];
	loading: boolean;
	session: SessionDetail | undefined;
}) {
	const assistant = useAssistant();
	const value: LlmPick | undefined = session?.connection_id
		? { connection_id: session.connection_id, llm: session.llm }
		: nextLlm(llms, assistant.pick);
	return (
		<div className="flex flex-col gap-1.5 border-b border-border px-3 py-2">
			<div className="flex items-center gap-1">
				<span className="min-w-0 flex-1 truncate font-semibold" title={title}>
					{title}
				</span>
				<Button
					size="icon-xs"
					variant="ghost"
					aria-label="History"
					title="History"
					onClick={assistant.showHistory}
				>
					<History />
				</Button>
				<Button
					size="icon-xs"
					variant="ghost"
					aria-label="New conversation"
					title="New conversation"
					onClick={() => assistant.openSession(null)}
				>
					<Plus />
				</Button>
				<Button
					size="icon-xs"
					variant="ghost"
					aria-label="Close the assistant"
					title="Close ⌘J"
					onClick={() => assistant.setOpen(false)}
				>
					<X />
				</Button>
			</div>
			<div className="flex items-center gap-2">
				<LlmPicker
					llms={llms}
					loading={loading}
					value={value}
					onPick={(pick) => assistant.choose(pick, session)}
				/>
				<Badge
					variant="outline"
					tone="muted"
					title="Nothing changes until you accept a step"
				>
					Read only
				</Badge>
			</div>
		</div>
	);
}

/** The assistant's right region: the thread, or History, one step back from it. */
export function AssistantPanel() {
	const assistant = useAssistant();
	return assistant.view === "history" ? (
		<HistoryList graph={assistant.graph ?? ""} />
	) : (
		<AssistantChat />
	);
}

function AssistantChat() {
	const assistant = useAssistant();
	const settings = useSettingsRoute();
	const graph = assistant.graph ?? "";
	const llms = useAssistantLlms(graph, !!assistant.graph);
	const session = useAssistantSession(graph, assistant.sessionId);
	const live = assistant.live;

	const saved = useMemo<PanelTurn[]>(
		() =>
			(session.data?.turns ?? []).filter((t) => t.n !== live?.n).map(fromSaved),
		[session.data, live?.n],
	);
	const turns = useMemo(() => (live ? [...saved, live] : saved), [saved, live]);
	const title = session.data?.title || live?.question || "New conversation";
	const using = nextLlm(llms.data, assistant.pick);
	const navigate = useNavigate();
	const ensureLlms = useEnsureAssistantLlms(graph);
	const decide = useDecide(graph);
	const [errors, setErrors] = useState<Map<string, string>>(new Map());
	const proposalIds = useMemo(
		() =>
			turns.flatMap((t) =>
				t.blocks.filter((b) => b.kind === "proposal").map((b) => String(b.id)),
			),
		[turns],
	);
	const proposals = useProposals(graph, proposalIds);
	const liveState = useMemo<LiveState>(() => {
		const now = new Map<string, { summary: string; steps: EngineStep[] }>();
		proposals.forEach((q, i) => {
			if (q.data)
				now.set(proposalIds[i], {
					summary: q.data.summary,
					steps: q.data.steps as unknown as EngineStep[],
				});
		});
		return {
			proposals: now,
			busy: decide.isPending ? (decide.variables?.proposal ?? null) : null,
			errors,
			applied: assistant.applied,
		};
	}, [
		proposals,
		proposalIds,
		decide.isPending,
		decide.variables,
		errors,
		assistant.applied,
	]);

	const run = (d: Decision) => {
		setErrors((now) => {
			const next = new Map(now);
			next.delete(d.proposal);
			return next;
		});
		decide.mutate(d, {
			onError: (e) =>
				setErrors((now) =>
					new Map(now).set(
						d.proposal,
						typeof e === "object" && e && "detail" in e
							? String((e as { detail: unknown }).detail)
							: "The engine did not answer. Try again.",
					),
				),
		});
	};

	/** The turn an action came from, by its answer id `a<n>`. */
	const turnOf = (id: string) => turns.find((t) => `a${t.n}` === id);

	const act = (turnId: string, action: string, value: unknown) => {
		if (action === OPEN_SETTINGS) return settings.go("connections");
		if (action === "accept" || action === "reject") {
			const id = String(value);
			const cut = id.lastIndexOf(":");
			return run({
				proposal: id.slice(0, cut),
				action,
				n: Number(id.slice(cut + 1)),
			});
		}
		const turn = turnOf(turnId);
		if (!turn) return;
		if (action === "accept-all") {
			// The proposal in that turn with open steps; a turn proposes once.
			const id = turn.blocks
				.filter((b) => b.kind === "proposal")
				.map((b) => String(b.id))
				.find((p) =>
					(liveState.proposals.get(p)?.steps ?? []).some(
						(st) => st.state === "open",
					),
				);
			if (id) run({ proposal: id, action: "accept-all" });
			return;
		}
		const [verb, index] = action.split(":");
		const b: EngineBlock | undefined = turn.blocks[Number(index)];
		if (verb === "open-board" && b?.kind === "board")
			return navigate(explorePaths.board(graph, String(b.board)));
		if (verb === "open-story" && b?.kind === "story")
			return navigate(
				explorePaths.board(graph, String(b.board), undefined, true),
			);
		if (b?.kind !== "filters" || (verb !== "apply" && verb !== "clear")) return;
		const where = Object.entries((b.where ?? {}) as Record<string, string>).map(
			([k, v]) => `${k}:${v}`,
		);
		const to = modelPaths.records(graph, String(b.model), String(b.type));
		assistant.markApplied(filtersKey(turn.n, Number(index)), verb === "apply");
		navigate(
			verb === "apply"
				? `${to}${recordSearch(String(b.q ?? ""), where, "assistant")}`
				: to,
		);
	};

	const spec = useMemo(
		() =>
			toSpec(
				assistant.sessionId ?? "new",
				title,
				turns,
				assistant.chips,
				session.data?.llm ?? using?.llm,
				PLACEHOLDER,
				liveState,
			),
		[
			assistant.sessionId,
			title,
			turns,
			assistant.chips,
			session.data?.llm,
			using?.llm,
			liveState,
		],
	);
	const noLlm = llms.isSuccess && llms.data.length === 0;

	return (
		<ChatSession
			spec={spec}
			variant="web"
			icons={ICONS}
			actions={["copy", "steps"]}
			header={
				<Header
					title={title}
					llms={llms.data ?? []}
					loading={llms.isPending}
					session={session.data}
				/>
			}
			emptyState={
				noLlm ? (
					<EmptyState
						icon={<Sparkles className="size-6" />}
						title="No LLM can answer yet"
						description="No LLM is in use on any LLM provider. An admin switches one on in Settings › Connections › an LLM provider › LLMs, and picks it as the assistant's default."
						actions={
							<Button variant="link" onClick={() => settings.go("connections")}>
								Open Settings › Connections
							</Button>
						}
					/>
				) : (
					<EmptyState
						icon={<Sparkles className="size-6" />}
						title={`Ask about ${graph}`}
						description="I read the models and the records as you. I never change anything: I propose, and you accept."
					/>
				)
			}
			onPrompt={async (e) => {
				// A new conversation starts with the LLM the picker shows, read first if it has not loaded.
				const pick = session.data
					? null
					: nextLlm(
							llms.data ?? (await ensureLlms().catch(() => [])),
							assistant.pick,
						);
				void assistant.ask(
					e.text,
					pick ? { connection_id: pick.connection_id, llm: pick.llm } : null,
				);
			}}
			onStop={assistant.stop}
			onRemoveContext={(e) => assistant.removeChip(e.id)}
			onAction={(e) => act(e.turn, e.action, e.value)}
		/>
	);
}
