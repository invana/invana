/**
 * The assistant in the shell's right region: a header (the conversation's
 * title, the Read only mark, History, a new conversation) over the kit's
 * `ChatSession`, whose spec Studio builds from the engine's turns. The LLM is
 * picked in the composer, and one LLM serves a whole conversation.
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
	type ComposerControl,
	ConversationList,
} from "@invana/assistant";
import { Badge, Button, EmptyState } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import {
	ArrowUp,
	ChartColumn,
	Copy,
	GitFork,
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
import { useForkBoard, useOpenBoards } from "@/explore/queries";
import { recordSearch } from "@/graphdata/RecordsPage";
import { modelPaths } from "@/model/paths";
import { useSettingsRoute } from "@/settings/route";
import { type LlmPick, nextLlm, useAssistant } from "./AssistantProvider";
import {
	type EngineStep,
	FORK_HERE,
	type ForkLine,
	filtersKey,
	fromSaved,
	type LiveState,
	OPEN_PARENT,
	OPEN_SETTINGS,
	type PanelTurn,
	toSpec,
} from "./conversation";
import {
	type AssistantLlm,
	type Decision,
	type EngineBlock,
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

/**
 * The composer's LLM control: the LLMs by provider, the session's own too when it
 * is no longer offered. One that takes no tools is listed, not pickable. The
 * kit opens it upward and holds it shut while a run is live.
 */
function llmControl(
	llms: AssistantLlm[],
	loading: boolean,
	value: LlmPick | undefined,
): ComposerControl {
	const listed = value && llms.some((l) => pickKey(l) === pickKey(value));
	return {
		id: "model",
		label: "LLM",
		align: "start",
		value: value ? pickKey(value) : undefined,
		placeholder: loading ? "" : "No LLM in use",
		note: "LLMs in use. One that takes no tools cannot run the assistant.",
		options: [
			...(value && !listed
				? [{ value: pickKey(value), label: value.llm }]
				: []),
			...llms.map((l) => ({
				value: pickKey(l),
				label: l.llm,
				group: l.connection,
				hint: [l.default && "the default", l.tools ? "tools" : "no tools"]
					.filter(Boolean)
					.join(" · "),
				disabled: !l.tools,
			})),
		],
	};
}

/**
 * The person's conversations in this Graph, one step back from the thread:
 * a row or New goes in again, as the thread's own History came here.
 */
function HistoryList({ graph }: { graph: string }) {
	const assistant = useAssistant();
	const navigate = useNavigate();
	const sessions = useAssistantSessions(graph);
	const items = useMemo(
		() =>
			(sessions.data ?? []).map((s) => ({
				id: s.id,
				title: s.title || "Untitled",
				at: s.updated_at,
				meta: s.board ? `${s.llm} · its board` : s.llm,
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
				if (e.type === "new-conversation") assistant.openOffBoard(null);
				if (e.type === "open-conversation") {
					// A board's conversation opens with its board; any other with none open.
					const board = sessions.data?.find((s) => s.id === e.id)?.board;
					if (!board) return assistant.openOffBoard(e.id);
					navigate(explorePaths.board(graph, board));
					assistant.openSession(e.id);
				}
			}}
		/>
	);
}

function Header({
	title,
	onFork,
	error,
}: {
	title: string;
	/** A board's conversation forks from its last settled turn; none off a board. */
	onFork?: () => void;
	/** Why the last fork was refused. */
	error?: string;
}) {
	const assistant = useAssistant();
	return (
		<div className="border-b border-border">
			<div className="flex items-center gap-1 px-3 py-2">
				<span className="min-w-0 flex-1 truncate font-semibold" title={title}>
					{title}
				</span>
				<Badge
					variant="outline"
					tone="muted"
					title="Nothing changes until you accept a step"
				>
					Read only
				</Badge>
				{onFork ? (
					<Button
						size="icon-xs"
						variant="ghost"
						aria-label="Fork this conversation"
						title="Fork: a new board that carries on from here"
						onClick={onFork}
					>
						<GitFork />
					</Button>
				) : null}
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
					onClick={() => assistant.openOffBoard(null)}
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
			{error ? (
				<p role="alert" className="px-3 pb-2 text-sm text-destructive">
					{error}
				</p>
			) : null}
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
	// A turn that is streaming reaches the thread as patches (`stream`), so the spec
	// holds none of it: a spec that changed on every step would start the stream over.
	const streaming = live?.state === "running";
	const turns = useMemo(
		() => (live && !streaming ? [...saved, live] : saved),
		[saved, live, streaming],
	);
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
	// `useQueries` returns a new array each render; what changed is when its data did.
	const proposalsKey = proposals.map((q) => q.dataUpdatedAt).join(",");
	// A board's conversation forks: from its last turn in the header, from any answer under it.
	const board = session.data?.board ?? undefined;
	const forkBoard = useForkBoard(graph);
	const forkAt = (turn?: number) =>
		board &&
		forkBoard.mutate(
			{ board, turn },
			{
				onSuccess: (made) =>
					navigate(explorePaths.board(graph, made.id, made.world.name)),
			},
		);
	// biome-ignore lint/correctness/useExhaustiveDependencies: proposalsKey stands for proposals
	const liveState = useMemo<LiveState>(() => {
		const now: LiveState["proposals"] = new Map();
		proposals.forEach((q, i) => {
			if (q.data)
				now.set(proposalIds[i], {
					summary: q.data.summary,
					steps: q.data.steps as unknown as EngineStep[],
					proposedAt: q.data.created_at,
				});
		});
		return {
			proposals: now,
			busy: decide.isPending ? (decide.variables?.proposal ?? null) : null,
			errors,
			applied: assistant.applied,
		};
	}, [
		board,
		proposalsKey,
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
		if (action === FORK_HERE) return forkAt(Number(turnId.slice(1)));
		if (action === OPEN_PARENT && fork?.board)
			return navigate(explorePaths.board(graph, fork.board.id));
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

	// A fork: the parent's last turn it reads, and the parent's board to link back to.
	const sessions = useAssistantSessions(graph, !!session.data?.forked_from);
	const parentBoard =
		sessions.data?.find((s) => s.id === session.data?.forked_from)?.board ??
		undefined;
	const [parent] = useOpenBoards(graph, parentBoard ? [parentBoard] : []);
	const fork = useMemo<ForkLine | undefined>(
		() =>
			session.data?.forked_from
				? {
						at: session.data.forked_at_turn ?? 0,
						board:
							parentBoard && parent?.data
								? { id: parentBoard, title: parent.data.title }
								: undefined,
					}
				: undefined,
		[session.data, parentBoard, parent?.data],
	);

	const value: LlmPick | undefined = session.data?.connection_id
		? { connection_id: session.data.connection_id, llm: session.data.llm }
		: using
			? { connection_id: using.connection_id, llm: using.llm }
			: undefined;
	// biome-ignore lint/correctness/useExhaustiveDependencies: value is read from its parts
	const controls = useMemo(
		() => [llmControl(llms.data ?? [], llms.isPending, value)],
		[llms.data, llms.isPending, value?.connection_id, value?.llm],
	);
	const spec = useMemo(
		() =>
			toSpec(
				assistant.sessionId ?? "new",
				title,
				turns,
				assistant.chips,
				PLACEHOLDER,
				liveState,
				controls,
				fork,
			),
		[
			assistant.sessionId,
			title,
			turns,
			assistant.chips,
			liveState,
			controls,
			fork,
		],
	);
	const noLlm = llms.isSuccess && llms.data.length === 0;

	return (
		<ChatSession
			spec={spec}
			stream={assistant.stream}
			icons={ICONS}
			actions={
				// A board's conversation forks from any answer, beside its steps and report.
				board
					? [
							// First, so showing on hover adds it beside the others and moves neither.
							{
								id: FORK_HERE,
								label: "Fork from here",
								icon: <GitFork />,
								reveal: "hover",
							},
							"steps",
							"report",
						]
					: ["steps", "report"]
			}
			header={
				<Header
					title={title}
					onFork={board ? () => forkAt() : undefined}
					error={forkBoard.error ? problemMessage(forkBoard.error) : undefined}
				/>
			}
			emptyState={
				noLlm ? (
					<EmptyState
						icon={<Sparkles className="size-6" />}
						title="No LLM can answer yet"
						description="No LLM is in use on any LLM provider. Switch one on in Settings › Connections › an LLM provider › LLMs, and picks it as the assistant's default."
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
			onSetting={(e) => {
				if (e.id !== "model") return;
				const [connection_id, ...rest] = e.value.split("|");
				assistant.choose({ connection_id, llm: rest.join("|") }, session.data);
			}}
			onStop={assistant.stop}
			onRemoveContext={(e) => assistant.removeChip(e.id)}
			onAction={(e) => act(e.turn, e.action, e.value)}
		/>
	);
}
