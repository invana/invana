/**
 * The assistant's state for the whole app, held above the shell's frame so it
 * survives moving between pages: whether the panel is open, the built-in the
 * route picks (`builtinOf`), the session in it, the context chips, the agent
 * picked for the next session, and the turn that is streaming. The open flag
 * is kept per browser; the rest lasts the visit.
 *
 *     <AssistantProvider graph={graph}>…</AssistantProvider>
 *     const assistant = useAssistant();
 *     assistant.toggle();                                   // ⌘J does the same
 *     assistant.addChip({ kind: "type", ref: "Air/airport", label: "Air.airport" });
 *     await assistant.ask("Which airports have no icao?", agentId);
 *     assistant.setPageContext([{ kind: "world", ref: "EU", label: "World EU" }]);  // sent with every turn
 *     await assistant.decide(request, "once");  // a tool on Ask: "once" · "session" · "deny"; the turn carries on
 *
 * A session per built-in: each product (and, for Explore and Model, each
 * Graph) keeps its last conversation, and moving to another product opens
 * that product's. A turn is read here, not in the panel, so it keeps
 * streaming when the panel closes or the page in the same product changes.
 *
 * A board has one conversation, so the panel follows the open board:
 *
 *     assistant.bindBoard({ id, session: board.session_id }, () => navigate(home));  // Explore, on each board
 *     assistant.bindBoard(null);              // no board open: back to the last conversation used off a board
 *     assistant.openOffBoard(null);           // New: leaves the board for an empty conversation
 */
import type { ConversationPatch, PatchSource } from "@invana/assistant";
import type { WorldDefinitionData } from "@invana/ui";
import { isNoAnswer } from "@invana-studio/api-client";
import { useQueryClient } from "@tanstack/react-query";
import {
	createContext,
	type ReactNode,
	useCallback,
	useContext,
	useEffect,
	useLayoutEffect,
	useMemo,
	useRef,
	useState,
} from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router";
import { healthWhenKnown } from "@/app/Disconnected";
import { explorePaths } from "@/explore/paths";
import { BUILTINS, type BuiltinKey, builtinOf } from "./builtins";
import {
	answer,
	askOf,
	block,
	type ContextChip,
	chipId,
	exchange,
	fromSaved,
	NO_LIVE,
	type PanelRequest,
	type PanelTurn,
	traceStepOf,
} from "./conversation";
import {
	askTurn,
	assistantKeys,
	decideRequest,
	type Reply,
	readSession,
	type SessionDetail,
	stopRun,
	type TurnDone,
	type TurnEvent,
	useStartSession,
} from "./queries";
import { STOPPED } from "./stream";

const OPEN_KEY = "invana.assistant.open";

/** The World a page reads in: its name in routes (`ref`) and its definition, for the chip. */
export interface PageWorld {
	ref: string;
	definition: WorldDefinitionData;
}

export interface AssistantState {
	/** The built-in the route picks; null where the panel is off. */
	builtin: BuiltinKey | null;
	/** The Graph its sessions are in: the open one for Explore and Model, none for Access and Agents. */
	graph: string | undefined;
	open: boolean;
	setOpen: (open: boolean) => void;
	toggle: () => void;
	/** The session shown; null is a new conversation, started on the first question. */
	sessionId: string | null;
	openSession: (id: string | null) => void;
	/**
	 * The open board, or null when none: the panel shows the board's conversation (an empty one
	 * when it has none), and goes back to the last conversation used off a board when none is
	 * open. `leave` closes the board, for a conversation that is not its own.
	 */
	bindBoard: (
		board: { id: string; session: string | null } | null,
		leave?: () => void,
	) => void;
	/** A conversation with no board (null: a new one); the open board, if any, is left. */
	openOffBoard: (id: string | null) => void;
	/** The board in the address is still loading: a question asked now waits until it is bound. */
	holdBoard: () => void;
	/** The thread, or the list of conversations one step back from it. */
	view: "chat" | "history";
	/** History: go back one step to the list of conversations. */
	showHistory: () => void;
	chips: ContextChip[];
	/** Add a chip above the composer; the panel opens unless `open` is false (a selection on a board). */
	addChip: (chip: ContextChip, open?: boolean) => void;
	removeChip: (id: string) => void;
	/** What the open page adds to every turn, after the chips — Explore's World and open board; not removable. */
	pageContext: ContextChip[];
	setPageContext: (items: ContextChip[]) => void;
	/** The World the open page reads in, drawn as the session's "Reads in" strip — Explore's; null elsewhere. */
	pageWorld: PageWorld | null;
	setPageWorld: (world: PageWorld | null) => void;
	/** The agent picked for the next conversation, on its LLM; null is the route's built-in. */
	agent: string | null;
	/** Pick the agent; another agent than the open conversation's starts a new one. */
	choose: (agent: string, current: SessionDetail | undefined) => void;
	/** The turn streaming, or the last one refused, drawn after the saved ones. */
	live: PanelTurn | null;
	/**
	 * The streaming turn as patches for `<ChatSession stream>`: every patch from the
	 * start, then the new ones as they arrive. Opened again (the panel remounts, the
	 * spec changes), it replays, so what is drawn never misses a step. Null when no
	 * turn is streaming.
	 */
	stream: ((signal: AbortSignal) => PatchSource) | null;
	running: boolean;
	/**
	 * The product whose turn streams in another conversation (moving to another product keeps it going), else
	 * null: one turn streams at a time, so the composer here is held until it ends.
	 */
	busyElsewhere: string | null;
	/** Filters blocks applied to Records, as `<turn>:<block index>`; kept across pages. */
	applied: Set<string>;
	markApplied: (key: string, on: boolean) => void;
	/** Ask; a new conversation runs as `using`, the agent the composer shows. */
	ask: (question: string, using: string) => Promise<void>;
	/** The open session's id, starting it as `using` first when there is none, as a first question would. */
	begin: (using: string) => Promise<string>;
	/** The request being decided. */
	deciding: string | undefined;
	/** Approve (once, or for this conversation) or deny a request of the open session; its turn streams on. */
	decide: (request: PanelRequest, reply: Reply) => Promise<void>;
	/** Stop the running turn, or the one held on the person's approval (its request denied). */
	stop: () => void;
}

const AssistantContext = createContext<AssistantState | null>(null);

/** The assistant's state; only under `AssistantProvider`. */
export function useAssistant(): AssistantState {
	const state = useContext(AssistantContext);
	if (!state)
		throw new Error("useAssistant needs an AssistantProvider above it.");
	return state;
}

function readOpen(): boolean {
	try {
		return localStorage.getItem(OPEN_KEY) === "true";
	} catch {
		return false;
	}
}

function keepOpen(open: boolean) {
	try {
		localStorage.setItem(OPEN_KEY, String(open));
	} catch {
		// A private window keeps it for this visit only.
	}
}

/** A turn's patches as they are made: read from the start, however late it is opened. */
class PatchLog {
	private patches: ConversationPatch[] = [];
	private wake: (() => void) | null = null;
	private done = false;

	push(...next: ConversationPatch[]) {
		this.patches.push(...next);
		this.wake?.();
	}

	end() {
		this.done = true;
		this.wake?.();
	}

	source = (signal: AbortSignal): PatchSource =>
		this.read(signal) as PatchSource;

	private async *read(signal: AbortSignal) {
		let at = 0;
		while (!signal.aborted) {
			if (at < this.patches.length) {
				const batch = this.patches.slice(at);
				at = this.patches.length;
				yield batch;
			} else if (this.done) {
				return;
			} else {
				await new Promise<void>((resolve) => {
					this.wake = resolve;
					signal.addEventListener("abort", () => resolve(), { once: true });
				});
			}
		}
	}
}

function isProblem(e: unknown): e is { code: string; detail: string } {
	return typeof e === "object" && e !== null && "code" in e && "detail" in e;
}

export function AssistantProvider({
	graph: openGraph,
	page,
	children,
}: {
	/** The open Graph, if any. */
	graph: string | undefined;
	/** The screen the person is on, as its breadcrumb reads; sent with each question. */
	page: string;
	children: ReactNode;
}) {
	const queryClient = useQueryClient();
	const { pathname } = useLocation();
	const builtin = builtinOf(pathname);
	const graph = builtin && BUILTINS[builtin].inGraph ? openGraph : undefined;
	const [open, setOpenState] = useState(readOpen);
	const [sessionId, setSessionId] = useState<string | null>(null);
	const [view, setView] = useState<"chat" | "history">("chat");
	const [chips, setChips] = useState<ContextChip[]>([]);
	const [pageContext, setPageState] = useState<ContextChip[]>([]);
	// Read by a question that waited for its board, before the page has drawn again.
	const page_ = useRef<ContextChip[]>([]);
	const setPageContext = useCallback((items: ContextChip[]) => {
		page_.current = items;
		setPageState(items);
	}, []);
	const [pageWorld, setPageWorld] = useState<PageWorld | null>(null);
	const [agent, setAgent] = useState<string | null>(null);
	const [live, setLive] = useState<PanelTurn | null>(null);
	// The session the live turn is in: moving to another product keeps it streaming, shown with its own session only.
	const [liveSession, setLiveSession] = useState<string | null>(null);
	// The built-in the live turn was asked of, to name it where another product's composer is held.
	const [liveOf, setLiveOf] = useState<BuiltinKey | null>(null);
	const builtinNow = useRef(builtin);
	builtinNow.current = builtin;
	const streaming = useRef(false);
	streaming.current = live?.state === "running";
	const [stream, setStream] = useState<PatchLog["source"] | null>(null);
	const [applied, setApplied] = useState<Set<string>>(new Set());
	const [deciding, setDeciding] = useState<string | undefined>();
	const abort = useRef<AbortController | null>(null);
	const bound = useRef<string | null>(null); // the open board's id
	const leave = useRef<(() => void) | null>(null);
	const offBoard = useRef<string | null>(null); // the conversation to go back to when no board is open
	const made = useRef(new Map<string, string>()); // a board the assistant made → its session, until the board reads it
	const current = useRef<string | null>(null);
	current.current = sessionId;
	// While the board in the address loads, a question waits: asked earlier, it would start a
	// conversation with no board, which the board's own would then replace mid-answer.
	const held = useRef<{ ready: Promise<void>; release: () => void } | null>(
		null,
	);
	const holdBoard = useCallback(() => {
		if (held.current) return;
		let release = () => {};
		const ready = new Promise<void>((r) => {
			release = r;
		});
		held.current = { ready, release };
	}, []);
	const start = useStartSession();
	const [params, setParams] = useSearchParams();
	const navigate = useNavigate();

	const setOpen = useCallback((next: boolean) => {
		setOpenState(next);
		keepOpen(next);
	}, []);
	const toggle = useCallback(() => {
		setOpenState((now) => {
			keepOpen(!now);
			return !now;
		});
	}, []);

	// ⌘J (Ctrl+J) opens and closes the panel where a built-in answers.
	useEffect(() => {
		if (!builtin) return;
		const onKey = (e: KeyboardEvent) => {
			if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "j") {
				e.preventDefault();
				toggle();
			}
		};
		window.addEventListener("keydown", onKey);
		return () => window.removeEventListener("keydown", onKey);
	}, [builtin, toggle]);

	const openSession = useCallback((id: string | null) => {
		abort.current?.abort();
		setSessionId(id);
		setView("chat");
		setLive(null);
		setApplied(new Set());
	}, []);

	// A session per built-in, and per Graph for Explore and Model: another one opens its own last
	// conversation (off any board). A layout effect, so it lands before a page's own effects bind a board.
	const scope = builtin ? `${builtin}:${graph ?? ""}` : null;
	const scopeAt = useRef<string | null>(null);
	const lastOf = useRef(new Map<string, string | null>());
	// biome-ignore lint/correctness/useExhaustiveDependencies: on the scope alone
	useLayoutEffect(() => {
		if (scopeAt.current) lastOf.current.set(scopeAt.current, offBoard.current);
		scopeAt.current = scope;
		bound.current = null;
		leave.current = null;
		offBoard.current = scope ? (lastOf.current.get(scope) ?? null) : null;
		setAgent(null);
		setChips([]);
		if (!streaming.current) return openSession(offBoard.current);
		// A turn streaming in the product left keeps going; going back shows it.
		setSessionId(offBoard.current);
		setView("chat");
		setApplied(new Set());
	}, [scope]);

	const bindBoard = useCallback(
		(
			board: { id: string; session: string | null } | null,
			away?: () => void,
		) => {
			leave.current = board ? (away ?? null) : null;
			const waiting = held.current;
			held.current = null;
			if (bound.current === (board?.id ?? null)) return waiting?.release();
			bound.current = board?.id ?? null;
			const target = board
				? (board.session ?? made.current.get(board.id) ?? null)
				: offBoard.current;
			if (board && target === offBoard.current) offBoard.current = null; // it is the board's now
			if (target !== current.current) openSession(target);
			waiting?.release();
		},
		[openSession],
	);

	const openOffBoard = useCallback(
		(id: string | null) => {
			offBoard.current = id;
			if (bound.current && leave.current) leave.current();
			else openSession(id);
		},
		[openSession],
	);

	// `?assistant=<session>` goes back into that conversation: a run's Open the conversation links to it.
	// A board's conversation opens with its board; any other with no board open.
	useEffect(() => {
		const id = params.get("assistant");
		if (!builtin || !id) return;
		const rest = new URLSearchParams(params);
		rest.delete("assistant");
		setParams(rest, { replace: true });
		setOpen(true);
		void readSession(id)
			.then((s) => {
				if (!s.board || !s.graph) return openOffBoard(id);
				navigate(explorePaths.board(s.graph, s.board));
				openSession(id);
			})
			.catch(() => openOffBoard(id)); // the thread says why it cannot be read
	}, [
		builtin,
		params,
		setParams,
		openSession,
		openOffBoard,
		setOpen,
		navigate,
	]);

	const showHistory = useCallback(() => setView("history"), []);

	const markApplied = useCallback((key: string, on: boolean) => {
		setApplied((now) => {
			const next = new Set(now);
			if (on) next.add(key);
			else next.delete(key);
			return next;
		});
	}, []);

	const addChip = useCallback(
		(chip: ContextChip, open = true) => {
			setChips((now) =>
				now.some((c) => chipId(c) === chipId(chip)) ? now : [...now, chip],
			);
			if (open) setOpen(true);
		},
		[setOpen],
	);
	const removeChip = useCallback((id: string) => {
		setChips((now) => now.filter((c) => chipId(c) !== id));
	}, []);

	const choose = useCallback(
		(next: string, current: SessionDetail | undefined) => {
			setAgent(next);
			// One agent per conversation: another agent is another conversation, so it leaves the board.
			if (current && current.agent_id !== next) openOffBoard(null);
		},
		[openOffBoard],
	);

	const running = live?.state === "running";
	const shown = live && liveSession === sessionId ? live : null;
	const busyElsewhere =
		running && liveSession !== sessionId && liveOf
			? BUILTINS[liveOf].product
			: null;

	/**
	 * Read a turn's events into the live turn and the patches the thread draws: a new turn's, or a waiting
	 * one's as it carries on after its request is decided. `opening` are the patches it starts from.
	 */
	const follow = useCallback(
		async (
			id: string,
			turn: PanelTurn,
			opening: ConversationPatch[],
			events: (signal: AbortSignal) => AsyncGenerator<TurnEvent>,
		) => {
			const n = turn.n;
			setLiveSession(id);
			setLiveOf(builtinNow.current);
			setLive(turn);
			const log = new PatchLog();
			log.push(...opening);
			setStream(() => log.source);
			const controller = new AbortController();
			abort.current = controller;
			const tools = [...turn.tools];
			const blocks = [...turn.blocks];
			/** How long the turn has run: what a turn that failed while streaming took. */
			const ran = () => Date.now() - Date.parse(turn.created_at);
			/** The answer as it stands, whole: how a settled or refused turn is drawn in place. */
			const settle = (now: PanelTurn): ConversationPatch => {
				const {
					id: _id,
					role: _role,
					kind: _kind,
					...fields
				} = answer(now, NO_LIVE);
				return { op: "update-turn", turn: `a${now.n}`, fields };
			};
			try {
				for await (const e of events(controller.signal)) {
					if (e.event === "step") {
						tools.push(e.data);
						log.push({
							op: "add-trace-step",
							turn: `a${n}`,
							step: traceStepOf(e.data, tools.length - 1),
						});
						setLive((now) => (now ? { ...now, tools: [...tools] } : now));
					} else if (e.event === "block") {
						blocks.push(e.data);
						if (e.data.kind === "board" && e.data.action === "created")
							made.current.set(String(e.data.board), id);
						const drawn = block(e.data, blocks.length - 1, n, NO_LIVE);
						if (drawn)
							log.push({ op: "add-block", turn: `a${n}`, block: drawn });
						setLive((now) =>
							now ? { ...now, blocks: [...now.blocks, e.data] } : now,
						);
					} else if (e.event === "request") {
						log.push({ op: "add-turn", turn: askOf(e.data) });
					} else if (e.event === "done") {
						const done: TurnDone = e.data;
						const settled: PanelTurn = {
							...turn,
							n: done.n,
							state: done.state,
							blocks: done.blocks,
							tools: done.tools,
							tokens_in: done.tokens_in,
							tokens_out: done.tokens_out,
							took_ms: done.took_ms,
							limit: done.limit,
							limit_at: done.limit_at,
						};
						log.push(settle(settled));
						setLive((now) => (now ? { ...now, ...settled } : now));
					} else if (e.event === "error") {
						log.push(
							settle({
								...turn,
								tools,
								blocks,
								state: "failed",
								error: e.data,
								took_ms: ran(),
							}),
						);
						setLive((now) =>
							now
								? { ...now, state: "failed", error: e.data, took_ms: ran() }
								: now,
						);
					}
				}
			} catch (e) {
				log.end();
				if (controller.signal.aborted) return;
				const took_ms = ran();
				const failed = (error: { code: string; detail: string }) =>
					setLive((now) =>
						now ? { ...now, state: "failed", error, took_ms } : now,
					);
				if (isProblem(e)) failed(e);
				else if (!isNoAnswer(e))
					failed({ code: "assistant.stopped", detail: STOPPED });
				else {
					// The answer stopped arriving: say so, then what the engine's health check settles on.
					const stopped = {
						code: "assistant.stopped",
						request_id: e.request_id,
					};
					const checking = {
						...stopped,
						detail: `${STOPPED} Checking the engine…`,
					};
					failed(checking);
					void healthWhenKnown().then((health) =>
						setLive((now) =>
							now?.error === checking
								? {
										...now,
										error: { ...stopped, detail: `${STOPPED} ${health}` },
									}
								: now,
						),
					);
				}
				// The saved turn and its steps, as the engine kept them.
				void queryClient.invalidateQueries({ queryKey: assistantKeys.all });
				return;
			}
			log.end();
			// The saved turn replaces the streamed one once it is read back; a failed one stays, with why.
			await queryClient.invalidateQueries({ queryKey: assistantKeys.all });
			setLive((now) =>
				now && !now.error && now.state !== "running" ? null : now,
			);
		},
		[queryClient],
	);

	const begin = useCallback(
		async (using: string) => {
			if (current.current) return current.current;
			const id = (await start.mutateAsync({ agent: using, graph })).id;
			setSessionId(id);
			if (bound.current === null) offBoard.current = id;
			return id;
		},
		[start.mutateAsync, graph],
	);

	const ask = useCallback(
		async (question: string, using: string) => {
			if (!builtin || running) return;
			if (held.current) await held.current.ready;
			const asked = [
				...chips,
				...page_.current.filter(
					(p) => !chips.some((c) => chipId(c) === chipId(p)),
				),
			];
			const base = {
				question,
				context: asked,
				blocks: [],
				tools: [],
				took_ms: 0,
				created_at: new Date().toISOString(),
			};
			let id = current.current;
			let n = 1;
			if (id === null) {
				try {
					id = (await start.mutateAsync({ agent: using, graph })).id;
				} catch (e) {
					setLiveSession(null);
					setLive({
						...base,
						n,
						state: "failed",
						error: isProblem(e)
							? e
							: { code: "unknown", detail: "The session could not start." },
					});
					return;
				}
				setSessionId(id);
				if (bound.current === null) offBoard.current = id;
			} else {
				const saved = queryClient.getQueryData<SessionDetail>(
					assistantKeys.session(id),
				);
				n = (saved?.turns.at(-1)?.n ?? 0) + 1;
			}
			const turn: PanelTurn = { ...base, n, state: "running" };
			const [question_, answering] = exchange(turn, NO_LIVE);
			await follow(
				id,
				turn,
				[
					{ op: "add-turn", turn: question_ },
					{ op: "add-turn", turn: answering },
				],
				(signal) =>
					askTurn(
						id,
						{
							question,
							context: asked.map((c) => ({ ...c })),
							page: page.slice(0, 200) || null,
						},
						signal,
					),
			);
		},
		[builtin, graph, running, chips, start, queryClient, page, follow],
	);

	const decide = useCallback(
		async (request: PanelRequest, reply: Reply) => {
			const id = current.current;
			if (!id || running || deciding) return;
			// The turn the request waits in: the session's waiting turn, drawn again as it carries on.
			const saved = queryClient
				.getQueryData<SessionDetail>(assistantKeys.session(id))
				?.turns.filter((t) => t.state === "waiting")
				.at(-1);
			if (!saved) return;
			setDeciding(request.id);
			const turn: PanelTurn = { ...fromSaved(saved), state: "running" };
			const decided: PanelRequest = {
				...request,
				state: reply === "deny" ? "denied" : "approved",
				scope: reply === "deny" ? null : reply,
				decided_at: new Date().toISOString(),
			};
			try {
				await follow(
					id,
					turn,
					[...exchange(turn, NO_LIVE), askOf(decided)].map((t) => ({
						op: "add-turn" as const,
						turn: t,
					})),
					(signal) => decideRequest(request.id, reply, signal),
				);
			} finally {
				setDeciding(undefined);
			}
		},
		[running, deciding, queryClient, follow],
	);

	const stop = useCallback(() => {
		if (liveSession && running) {
			void stopRun(liveSession).catch(() => undefined);
			return;
		}
		// A turn held on the person's approval: stopping it denies the request, so the thread reads again.
		const id = current.current;
		if (!id) return;
		void stopRun(id)
			.then(() =>
				Promise.all([
					queryClient.invalidateQueries({
						queryKey: assistantKeys.session(id),
					}),
					queryClient.invalidateQueries({ queryKey: assistantKeys.requests }),
				]),
			)
			.catch(() => undefined);
	}, [liveSession, running, queryClient]);

	const value = useMemo<AssistantState>(
		() => ({
			builtin,
			graph,
			open: open && !!builtin,
			setOpen,
			toggle,
			sessionId,
			openSession,
			bindBoard,
			openOffBoard,
			holdBoard,
			view,
			showHistory,
			chips,
			addChip,
			removeChip,
			pageContext,
			setPageContext,
			pageWorld,
			setPageWorld,
			agent,
			choose,
			live: shown,
			stream: shown?.state === "running" ? stream : null,
			running: shown?.state === "running",
			busyElsewhere,
			applied,
			markApplied,
			ask,
			begin,
			deciding,
			decide,
			stop,
		}),
		[
			builtin,
			graph,
			open,
			setOpen,
			toggle,
			sessionId,
			openSession,
			bindBoard,
			openOffBoard,
			holdBoard,
			view,
			showHistory,
			chips,
			addChip,
			removeChip,
			pageContext,
			setPageContext,
			pageWorld,
			agent,
			choose,
			shown,
			stream,
			busyElsewhere,
			applied,
			markApplied,
			ask,
			begin,
			deciding,
			decide,
			stop,
		],
	);

	return (
		<AssistantContext.Provider value={value}>
			{children}
		</AssistantContext.Provider>
	);
}
