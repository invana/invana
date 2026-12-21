/**
 * The assistant in the shell's right region, talking to the built-in the route
 * picks (Explore, Model, Access or Agents): a header (the agent's name, linking
 * to its page to tune it, beside the conversation's title; History, a new
 * conversation) over the kit's `ChatSession`, whose spec Studio builds from the
 * engine's turns. The composer's Agent select switches to any of the person's
 * agents, beside the LLM it runs on (read-only: the agent owns it); one agent
 * serves a whole conversation. History is one step back: the person's
 * conversations with this built-in (in this Graph for Explore and Model) in the
 * kit's `ConversationList`; a row or New goes in again.
 *
 *     rightSection={assistant.open ? { content: <AssistantPanel /> } : undefined}
 *
 * Nothing the panel does changes anything: it asks, and a proposal waits for
 * the person to accept it. A proposal is drawn as the engine reads it now;
 * Accept, Reject and Accept all go through the engine as the person, with a
 * fresh sign-in when the engine asks for one. Filters open Records filtered,
 * marked as the assistant's. A tool its job sets to **Ask** waits in the
 * thread as the kit's approval card, after the turn it waits in: **Approve
 * once**, **Approve for this conversation** or **Deny**, and the turn streams
 * on; settled, the card says what happened. A model or type a policy keeps
 * from the LLM is loud: a red alert above the composer, before the first
 * question and until it is fixed, a red `n blocked` badge in the header, and
 * an alert first in an answer that hit it. Its Fix opens the policy with the
 * model added at Metadata only, unsaved.
 */

import {
	ChatSession,
	type ChatSessionIcons,
	type ComposerControl,
	type ComposerReadout,
	ConversationList,
} from "@invana/assistant";
import { Badge, Button, EmptyState } from "@invana/ui";
import { problemOf } from "@invana-studio/api-client";
import { useQueryClient } from "@tanstack/react-query";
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
import { Link, useNavigate } from "react-router";
import { accessPaths, type PolicyTab } from "@/access/paths";
import { policyKeys } from "@/access/queries";
import { agentPaths } from "@/agents/paths";
import {
	type Agent,
	agentKeys,
	type LlmChoice,
	useAgents,
	useLlmChoices,
} from "@/agents/queries";
import { useProblemWords } from "@/app/Disconnected";
import { useFreshSignIn } from "@/app/FreshSignIn";
import { type Fix, problemAlert } from "@/app/problems";
import { explorePaths } from "@/explore/paths";
import { useForkBoard, useOpenBoards } from "@/explore/queries";
import { ACTIONS } from "@/explore/toKit";
import { recordSearch } from "@/graphdata/RecordsPage";
import { modelPaths } from "@/model/paths";
import { useSettingsRoute } from "@/settings/route";
import { useAssistant } from "./AssistantProvider";
import type { BuiltinKey } from "./builtins";
import { capFixFor, capStep } from "./cap";
import {
	type EngineStep,
	FORK_HERE,
	type ForkLine,
	filtersKey,
	fromSaved,
	type LiveState,
	OPEN_PARENT,
	type PanelRequest,
	type PanelTurn,
	requestsByTurn,
	requestTurnId,
	stepWhat,
	toSpec,
} from "./conversation";
import {
	banner,
	fixDecisionOf,
	fixOf,
	HIDDEN_LLM,
	HIDDEN_POLICY,
	RETRY_TURN,
} from "./hidden";
import {
	assistantKeys,
	type Decision,
	type EngineBlock,
	type Hidden,
	type Reply,
	useAssistantSession,
	useAssistantSessions,
	useCapFix,
	useDecide,
	useFix,
	useFixes,
	useHiddenBefore,
	useProposals,
	useReadiness,
	useRequests,
} from "./queries";

const NOTHING_HIDDEN: Hidden = { items: [], every: false, llms: [] };
const PLACEHOLDER = "Ask, or say what to change; I propose, you accept";
const WAITING = "Waiting for your approval";
const FIX_FAILED = {
	code: "unknown",
	detail: "The Fix could not be written. Try again.",
};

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

const AGENT_ICON =
	"M8 1.5v3M8 11.5v3M1.5 8h3M11.5 8h3M3.4 3.4l2 2M10.6 10.6l2 2M3.4 12.6l2-2M10.6 5.4l2-2";

/** What a conversation runs on: a provider (null once deleted) and an LLM. */
interface RunsOn {
	connection_id: string | null;
	llm: string;
}

/**
 * The composer's agent control: the person's agents, the built-ins first, each
 * with the LLM it runs on. The kit opens it upward and holds it shut while a
 * run is live.
 */
function agentControl(
	agents: Agent[],
	value: string | undefined,
): ComposerControl {
	return {
		id: "agent",
		label: "Agent",
		icon: AGENT_ICON,
		align: "start",
		value,
		placeholder: "",
		note: "The agent owns its LLM. Another agent starts a new conversation.",
		options: agents.map((a) => ({
			value: a.id,
			label: a.name,
			group: a.builtin_key ? "built in" : "yours",
			hint: a.llm ?? "your default LLM",
		})),
	};
}

/**
 * The LLM the conversation runs on, read-only, with a dot for where it sends:
 * the agent owns it, so it is changed on the agent. An agent with none, and no
 * default LLM, says so: a question would be refused.
 */
function llmReadout(
	on: RunsOn | undefined,
	choices: LlmChoice[] | undefined,
): ComposerReadout[] {
	if (!choices) return [];
	if (!on)
		return [
			{
				id: "llm",
				label: "The agent's LLM, change it on the agent",
				text: "no LLM, set one on the agent",
				tone: "muted",
				toneLabel: "No LLM",
			},
		];
	const choice = choices.find(
		(c) => c.connection_id === on.connection_id && c.llm === on.llm,
	);
	const where = choice ? (choice.private ? "Private" : "Cloud") : undefined;
	return [
		{
			id: "llm",
			label: "The agent's LLM, change it on the agent",
			text: on.llm,
			tone: where === "Private" ? "success" : where ? "warning" : undefined,
			toneLabel: where,
		},
	];
}

/** What a new conversation with a built-in says before the first question. */
function emptyOf(
	key: BuiltinKey | null,
	graph: string,
): { title: string; description: string } {
	const never = "I never change anything: I propose, and you accept.";
	if (key === "access")
		return {
			title: "Ask who can see what",
			description: `I read your policies and what they let your agents see, in every Graph you own. ${never}`,
		};
	if (key === "agents")
		return {
			title: "Ask about your agents",
			description: `I read your agents, their jobs and their runs. ${never}`,
		};
	return {
		title: `Ask about ${graph}`,
		description: `I read the models and the records as you. ${never}`,
	};
}

/** The person's built-in the route picks, as the engine lists it. */
function useBuiltin(key: BuiltinKey | null): Agent | undefined {
	const agents = useAgents();
	return key ? agents.data?.find((a) => a.builtin_key === key) : undefined;
}

/**
 * The person's conversations with this built-in (in this Graph for Explore and
 * Model), one step back from the thread: a row or New goes in again, as the
 * thread's own History came here. Agents' History also lists the person's
 * conversations with their own agents, each named by its agent: a run's
 * Open the conversation opens them on Agents.
 */
function HistoryList() {
	const assistant = useAssistant();
	const navigate = useNavigate();
	const agents = useAgents();
	const builtin = useBuiltin(assistant.builtin);
	const graph = assistant.graph;
	const ownAgents = assistant.builtin === "agents";
	const sessions = useAssistantSessions(builtin?.id, graph, true, ownAgents);
	const items = useMemo(
		() =>
			(sessions.data ?? []).map((s) => {
				const own =
					s.agent_id !== builtin?.id
						? agents.data?.find((a) => a.id === s.agent_id)?.name
						: undefined;
				const llm = own ? `${own} · ${s.llm}` : s.llm;
				return {
					id: s.id,
					title: s.title || "Untitled",
					at: s.updated_at,
					meta: s.board ? `${llm} · its board` : llm,
				};
			}),
		[sessions.data, agents.data, builtin?.id],
	);
	return (
		<ConversationList
			items={items}
			activeId={assistant.sessionId}
			title={
				graph
					? `Your conversations with ${builtin?.name ?? "it"} in ${graph}`
					: ownAgents
						? `Your conversations with ${builtin?.name ?? "it"} and your own agents`
						: `Your conversations with ${builtin?.name ?? "it"}`
			}
			note="Only you see your conversations."
			icons={{ newChat: <Plus />, close: <X /> }}
			onClose={() => assistant.setOpen(false)}
			onEvent={(e) => {
				if (e.type === "new-conversation") assistant.openOffBoard(null);
				if (e.type === "open-conversation") {
					// A board's conversation opens with its board; any other with none open.
					const board = sessions.data?.find((s) => s.id === e.id)?.board;
					if (!board || !graph) return assistant.openOffBoard(e.id);
					navigate(explorePaths.board(graph, board));
					assistant.openSession(e.id);
				}
			}}
		/>
	);
}

function Header({
	agent,
	title,
	onFork,
	error,
	blocked,
}: {
	/** The agent the conversation runs as: its name links to its page, to tune it. */
	agent: Agent | undefined;
	title: string;
	/** A board's conversation forks from its last settled turn; none off a board. */
	onFork?: () => void;
	/** Why the last fork was refused. */
	error?: string;
	/** What a policy keeps from the LLM, until fixed: a red badge beside Read only. */
	blocked: number;
}) {
	const assistant = useAssistant();
	return (
		<div className="border-b border-border">
			<div className="flex items-center gap-1.5 px-3 py-2">
				<Sparkles className="size-3.5 shrink-0 text-primary" aria-hidden />
				{agent ? (
					<Link
						to={agentPaths.agent(agent.id)}
						title={`Tune ${agent.name}`}
						className="shrink-0 font-semibold hover:underline"
					>
						{agent.name}
					</Link>
				) : null}
				<span
					className="min-w-0 flex-1 truncate text-muted-foreground"
					title={title}
				>
					· {title}
				</span>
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
			<div className="flex items-center gap-2 px-3 pb-2">
				<span className="min-w-0 flex-1 truncate text-sm text-muted-foreground">
					{assistant.graph
						? assistant.graph
						: "No Graph: it reads every Graph you own"}
				</span>
				{blocked ? (
					<Badge
						tone="destructive"
						title="Something keeps this agent from the LLM or from asking; the alert above the composer says what"
					>
						{blocked} blocked
					</Badge>
				) : null}
				<Badge
					variant="outline"
					tone="muted"
					title="Nothing changes until you accept a step"
				>
					Read only
				</Badge>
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
	return assistant.view === "history" ? <HistoryList /> : <AssistantChat />;
}

function AssistantChat() {
	const words = useProblemWords();
	const assistant = useAssistant();
	const settings = useSettingsRoute();
	// Boards, records and forks are Explore's and Model's: they always have a Graph.
	const graph = assistant.graph ?? "";
	const agents = useAgents();
	const builtin = useBuiltin(assistant.builtin);
	const choices = useLlmChoices();
	const session = useAssistantSession(assistant.sessionId);
	const queryClient = useQueryClient();
	const fresh = useFreshSignIn();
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
	// The conversation's agent, else the one picked for the next, else the route's built-in.
	const agentId = session.data?.agent_id ?? assistant.agent ?? builtin?.id;
	const agent = agents.data?.find((a) => a.id === agentId);
	const navigate = useNavigate();
	const decide = useDecide(assistant.graph);
	// Invana's Fixes of hidden models: an open one takes its problem's place in the banner.
	const fixes = useFixes(assistant.sessionId);
	const fix = useFix();
	const capFix = useCapFix();
	const [errors, setErrors] = useState<Map<string, string>>(new Map());
	const proposalIds = useMemo(
		() =>
			turns.flatMap((t) =>
				t.blocks.filter((b) => b.kind === "proposal").map((b) => String(b.id)),
			),
		[turns],
	);
	const proposals = useProposals(proposalIds);
	// This session's tool requests, as the engine lists them: each with its turn, verb and destructive mark.
	const listed = useRequests();
	const requests = useMemo<PanelRequest[]>(
		() =>
			(listed.data ?? []).filter((r) => r.session_id === assistant.sessionId),
		[listed.data, assistant.sessionId],
	);
	const byTurn = useMemo(() => requestsByTurn(requests), [requests]);
	const waiting = requests.some((r) => r.state === "pending");
	const busyElsewhere = assistant.busyElsewhere;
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
			requests: byTurn,
			deciding: assistant.deciding,
			llms: session.data?.hidden.llms,
			hidden: session.data?.hidden.items.map((h) => h.model),
		};
	}, [
		byTurn,
		assistant.deciding,
		board,
		proposalsKey,
		proposalIds,
		decide.isPending,
		decide.variables,
		errors,
		assistant.applied,
		session.data?.hidden.llms,
		session.data?.hidden.items,
	]);

	/** Decide through the engine, signing in again first when it asks; a policy or agent step changes those pages. */
	const run = (d: Decision) => {
		setErrors((now) => {
			const next = new Map(now);
			next.delete(d.proposal);
			return next;
		});
		fresh
			.run(() => decide.mutateAsync(d))
			.then((done) => {
				if (assistant.sessionId) {
					// A decided Fix leaves the banner; an accepted one may show what was hidden.
					for (const key of [
						assistantKeys.fixes(assistant.sessionId),
						assistantKeys.session(assistant.sessionId),
						assistantKeys.readiness,
					])
						void queryClient.invalidateQueries({ queryKey: key });
				}
				if (!done || d.action === "reject") return;
				void queryClient.invalidateQueries({ queryKey: agentKeys.all });
				void queryClient.invalidateQueries({ queryKey: policyKeys.all });
			})
			.catch((e: unknown) =>
				setErrors((now) =>
					new Map(now).set(
						d.proposal,
						typeof e === "object" && e && "detail" in e
							? String((e as { detail: unknown }).detail)
							: "The engine did not answer. Try again.",
					),
				),
			);
	};

	/** A problem's fix (`problems.ts`): where it is made, or what it does; false when ``id`` is no fix. */
	const fixed = (id: Fix): boolean => {
		const go: Partial<Record<Fix, () => void>> = {
			"pick-llm": () => settings.go("connections"),
			"open-connection": () => settings.go("connections"),
			"change-llm": () => agentId && navigate(agentPaths.agent(agentId, "llm")),
			"attach-job": () =>
				agentId && navigate(agentPaths.agent(agentId, "access")),
			retry: () => {
				const last = turns.at(-1);
				if (last && agentId) void assistant.ask(last.question, agentId);
			},
			stop: assistant.stop,
		};
		go[id]?.();
		return id in go;
	};

	/** The turn an action came from, by its answer id `a<n>`. */
	const turnOf = (id: string) => turns.find((t) => `a${t.n}` === id);

	const act = (turnId: string, action: string, value: unknown) => {
		// The "Reads in" strip's World chip: its link opens the World in Model.
		if (turnId === "session") {
			const world = assistant.pageWorld;
			if (action === ACTIONS.openWorld && world)
				navigate(modelPaths.world(graph, world.ref));
			return;
		}
		if (fixed(action as Fix)) return;
		if (action === "open-policy") {
			// The policy that refused the turn, at the tab the refusal is about.
			const failed = turnOf(turnId)?.error;
			if (!failed?.policy_id) return;
			const tab: PolicyTab | undefined =
				failed.code === "access.tool_denied"
					? "tools"
					: failed.code === "access.path"
						? "files"
						: undefined;
			return navigate(accessPaths.policy(failed.policy_id, tab));
		}
		if (action.startsWith("switch-on:")) {
			// The connection's tab that holds the switch, the switch marked.
			return settings.go(`connections/${action.slice("switch-on:".length)}`);
		}
		if (action.startsWith("attach-cap:") && agentId) {
			// Invana writes the step, no LLM asked; before the first question, the conversation starts first.
			const connection = action.slice("attach-cap:".length);
			void assistant
				.begin(agentId)
				.then((session) => capFix.mutateAsync({ session, connection }))
				.catch(() => undefined); // the banner shows the problem
			return;
		}
		const model = fixOf(action);
		if (model && agentId) {
			// Invana writes the step, no LLM asked; before the first question, the conversation starts first.
			void assistant
				.begin(agentId)
				.then((session) => fix.mutateAsync({ session, model }))
				.catch(() => undefined); // the banner shows the problem
			return;
		}
		const decided = fixDecisionOf(action);
		if (decided) return run({ ...decided, n: 1 });
		if (action === RETRY_TURN) {
			const asked = turnOf(turnId);
			if (asked && agentId) void assistant.ask(asked.question, agentId);
			return;
		}
		if (action.startsWith(`${HIDDEN_POLICY}:`))
			return navigate(accessPaths.policy(action.split(":")[1]));
		if (action === HIDDEN_LLM && agentId)
			return navigate(agentPaths.agent(agentId, "llm"));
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
		if (action === "ask-again") {
			// A stale step is asked for again, against what is there now.
			const id = String(value);
			const cut = id.lastIndexOf(":");
			const found = liveState.proposals
				.get(id.slice(0, cut))
				?.steps.find((st) => st.n === Number(id.slice(cut + 1)));
			if (found && agentId)
				void assistant.ask(
					`That step no longer fits: ${found.kind} ${stepWhat(found.target)}. Propose it again against what is there now.`,
					agentId,
				);
			return;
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
	const sessions = useAssistantSessions(
		builtin?.id,
		assistant.graph,
		!!session.data?.forked_from,
	);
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

	// What a policy keeps from the LLM: the session's, read with it; before the first question, the agent's in this Graph.
	const before = useHiddenBefore(
		agentId,
		assistant.graph,
		!assistant.sessionId,
	);
	const hidden = assistant.sessionId
		? (session.data?.hidden ?? NOTHING_HIDDEN)
		: (before.data ?? NOTHING_HIDDEN);
	const ready = useReadiness(agentId);
	const problems = ready.data?.problems;
	const tools = useMemo(() => {
		// The session's own LLM once it started; before, the agent's, else the person's default.
		const on: RunsOn | undefined = session.data
			? session.data
			: agent?.llm
				? { connection_id: agent.connection_id ?? null, llm: agent.llm }
				: choices.data?.find((c) => c.default);
		return {
			alerts: [
				...(problems ?? []).map((p) => {
					const capped = capFixFor(p, fixes.data ?? []);
					return capped ? capStep(capped) : problemAlert(p);
				}),
				...banner(
					hidden,
					{
						llm: on?.llm ?? "The LLM",
						agent: agent?.name ?? "The agent",
						graph: assistant.graph ?? "",
					},
					fixes.data,
				),
				// A Fix that could not be written or decided says why, where it was asked.
				...(fix.error || capFix.error
					? [problemAlert(problemOf(fix.error ?? capFix.error) ?? FIX_FAILED)]
					: []),
				...(fixes.data ?? []).flatMap((f) => {
					const why = errors.get(f.id);
					return why ? [{ tone: "error" as const, title: why }] : [];
				}),
			],
			controls: agents.data ? [agentControl(agents.data, agentId)] : [],
			readouts: llmReadout(on, choices.data),
			// A tool call waits for the person: the composer is held, and Stop ends the turn. One turn streams
			// at a time: while another product's does, a question here is refused, so the composer says why.
			held: waiting
				? WAITING
				: busyElsewhere
					? `${busyElsewhere} is still answering in its conversation; ask when it finishes`
					: undefined,
		};
	}, [
		agents.data,
		choices.data,
		session.data,
		agent,
		agentId,
		waiting,
		busyElsewhere,
		hidden,
		problems,
		fixes.data,
		fix.error,
		capFix.error,
		errors,
		assistant.graph,
	]);
	const spec = useMemo(
		() =>
			toSpec(
				assistant.sessionId ?? "new",
				title,
				turns,
				assistant.chips,
				PLACEHOLDER,
				liveState,
				tools,
				fork,
				assistant.pageWorld?.definition,
			),
		[
			assistant.sessionId,
			title,
			turns,
			assistant.chips,
			liveState,
			tools,
			fork,
			assistant.pageWorld,
		],
	);
	const noLlm = choices.isSuccess && choices.data.length === 0;

	return (
		<>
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
						agent={agent}
						title={title}
						onFork={board ? () => forkAt() : undefined}
						blocked={hidden.items.length + (problems?.length ?? 0)}
						error={forkBoard.error ? words(forkBoard.error) : undefined}
					/>
				}
				emptyState={
					noLlm ? (
						<EmptyState
							icon={<Sparkles className="size-6" />}
							title="No LLM can answer yet"
							description="No LLM is switched on at any LLM provider, so no agent has one to run on. Switch one on in Settings › Connections › an LLM provider › LLMs."
							actions={
								<Button
									variant="link"
									onClick={() => settings.go("connections")}
								>
									Open Settings › Connections
								</Button>
							}
						/>
					) : (
						<EmptyState
							icon={<Sparkles className="size-6" />}
							{...emptyOf(assistant.builtin, graph)}
						/>
					)
				}
				onPrompt={(e) => {
					// A new conversation runs as the agent the composer shows.
					if (agentId) void assistant.ask(e.text, agentId);
				}}
				onSetting={(e) => {
					if (e.id === "agent") assistant.choose(e.value, session.data);
				}}
				onReadout={() => {
					if (agentId) navigate(agentPaths.agent(agentId, "llm"));
				}}
				onStop={assistant.stop}
				onRemoveContext={(e) => assistant.removeChip(e.id)}
				onAction={(e) => act(e.turn, e.action, e.value)}
				onReply={(e) => {
					const request = requests.find((r) => requestTurnId(r.id) === e.turn);
					if (request) void assistant.decide(request, e.value as Reply);
				}}
			/>
			{fresh.dialog}
		</>
	);
}
