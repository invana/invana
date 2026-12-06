/**
 * The assistant's state for the whole app, held above the shell's frame so it
 * survives moving between pages: whether the panel is open, the session in it,
 * the context chips, the LLM picked for the next session, and the turn that is
 * streaming. The open flag is kept per browser; the rest lasts the visit.
 *
 *     <AssistantProvider graph={graph}>…</AssistantProvider>
 *     const assistant = useAssistant();
 *     assistant.toggle();                                   // ⌘J does the same
 *     assistant.addChip({ kind: "type", ref: "Air/airport", label: "Air.airport" });
 *     await assistant.ask("Which airports have no icao?", null);
 *     assistant.setPageContext([{ kind: "world", ref: "EU", label: "World EU" }]);  // sent with every turn
 *
 * A turn is read here, not in the panel, so it keeps streaming when the panel
 * closes or the page changes. Moving to another Graph starts over.
 *
 * A board has one conversation, so the panel follows the open board:
 *
 *     assistant.bindBoard({ id, session: board.session_id }, () => navigate(home));  // Explore, on each board
 *     assistant.bindBoard(null);              // no board open: back to the last conversation used off a board
 *     assistant.openOffBoard(null);           // New: leaves the board for an empty conversation
 */
import type { ConversationPatch, PatchSource } from "@invana/assistant";
import { useQueryClient } from "@tanstack/react-query";
import {
	createContext,
	type ReactNode,
	useCallback,
	useContext,
	useEffect,
	useMemo,
	useRef,
	useState,
} from "react";
import { useNavigate, useSearchParams } from "react-router";
import { explorePaths } from "@/explore/paths";
import {
	answer,
	block,
	type ContextChip,
	chipId,
	exchange,
	NO_LIVE,
	type PanelTurn,
	traceStepOf,
} from "./conversation";
import {
	type AssistantLlm,
	askTurn,
	assistantKeys,
	readSession,
	type SessionDetail,
	stopRun,
	type ToolCall,
	type TurnDone,
	useStartSession,
} from "./queries";

const OPEN_KEY = "invana.assistant.open";

/** An LLM picked for the next session: its provider and its id. */
export interface LlmPick {
	connection_id: string;
	llm: string;
}

export interface AssistantState {
	/** The Graph the assistant reads; none outside a Graph. */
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
	/** The LLM for the next session; null is the assistant default. */
	pick: LlmPick | null;
	choose: (pick: LlmPick, current: SessionDetail | undefined) => void;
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
	/** Filters blocks applied to Records, as `<turn>:<block index>`; kept across pages. */
	applied: Set<string>;
	markApplied: (key: string, on: boolean) => void;
	/** Ask; a new conversation starts with `using`, the LLM the composer shows (null: the default). */
	ask: (question: string, using: LlmPick | null) => Promise<void>;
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
	graph,
	page,
	children,
}: {
	graph: string | undefined;
	/** The screen the person is on, as its breadcrumb reads; sent with each question. */
	page: string;
	children: ReactNode;
}) {
	const queryClient = useQueryClient();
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
	const [pick, setPick] = useState<LlmPick | null>(null);
	const [live, setLive] = useState<PanelTurn | null>(null);
	const [stream, setStream] = useState<PatchLog["source"] | null>(null);
	const [applied, setApplied] = useState<Set<string>>(new Set());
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
	const start = useStartSession(graph ?? "");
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

	// ⌘J (Ctrl+J) opens and closes the panel inside a Graph.
	useEffect(() => {
		if (!graph) return;
		const onKey = (e: KeyboardEvent) => {
			if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "j") {
				e.preventDefault();
				toggle();
			}
		};
		window.addEventListener("keydown", onKey);
		return () => window.removeEventListener("keydown", onKey);
	}, [graph, toggle]);

	// Another Graph is another conversation.
	// biome-ignore lint/correctness/useExhaustiveDependencies: reset on the Graph alone
	useEffect(() => {
		abort.current?.abort();
		setSessionId(null);
		offBoard.current = null;
		made.current.clear();
		setView("chat");
		setChips([]);
		setLive(null);
		setApplied(new Set());
	}, [graph]);

	const openSession = useCallback((id: string | null) => {
		abort.current?.abort();
		setSessionId(id);
		setView("chat");
		setLive(null);
		setApplied(new Set());
	}, []);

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

	// `?assistant=<session>` goes back into that conversation: Settings › Conversations links to it.
	// A board's conversation opens with its board; any other with no board open.
	useEffect(() => {
		const id = params.get("assistant");
		if (!graph || !id) return;
		const rest = new URLSearchParams(params);
		rest.delete("assistant");
		setParams(rest, { replace: true });
		setOpen(true);
		void readSession(graph, id)
			.then((s) => {
				if (!s.board) return openOffBoard(id);
				navigate(explorePaths.board(graph, s.board));
				openSession(id);
			})
			.catch(() => openOffBoard(id)); // the thread says why it cannot be read
	}, [graph, params, setParams, openSession, openOffBoard, setOpen, navigate]);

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
		(next: LlmPick, current: SessionDetail | undefined) => {
			setPick(next);
			// One LLM per session: another LLM is another conversation, so it leaves the board.
			if (
				current &&
				(current.connection_id !== next.connection_id ||
					current.llm !== next.llm)
			)
				openOffBoard(null);
		},
		[openOffBoard],
	);

	const running = live?.state === "running";

	const ask = useCallback(
		async (question: string, using: LlmPick | null) => {
			if (!graph || running) return;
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
					id = (await start.mutateAsync(using)).id;
				} catch (e) {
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
					assistantKeys.session(graph, id),
				);
				n = (saved?.turns.at(-1)?.n ?? 0) + 1;
			}
			const turn: PanelTurn = { ...base, n, state: "running" };
			setLive(turn);
			const log = new PatchLog();
			const [question_, answering] = exchange(turn, NO_LIVE);
			log.push(
				{ op: "add-turn", turn: question_ },
				{ op: "add-turn", turn: answering },
			);
			setStream(() => log.source);
			const controller = new AbortController();
			abort.current = controller;
			const tools: ToolCall[] = [];
			const blocks: PanelTurn["blocks"] = [];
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
				for await (const e of askTurn(
					graph,
					id,
					{
						question,
						context: asked.map((c) => ({ ...c })),
						page: page.slice(0, 200) || null,
					},
					controller.signal,
				)) {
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
							}),
						);
						setLive((now) =>
							now ? { ...now, state: "failed", error: e.data } : now,
						);
					}
				}
			} catch (e) {
				log.end();
				if (controller.signal.aborted) return;
				setLive((now) =>
					now
						? {
								...now,
								state: "failed",
								error: isProblem(e)
									? e
									: { code: "unknown", detail: "The answer stopped arriving." },
							}
						: now,
				);
				return;
			}
			log.end();
			// The saved turn replaces the streamed one once it is read back; a failed one stays, with why.
			await queryClient.invalidateQueries({
				queryKey: assistantKeys.all(graph),
			});
			setLive((now) =>
				now && !now.error && now.state !== "running" ? null : now,
			);
		},
		[graph, running, chips, start, queryClient, page],
	);

	const stop = useCallback(() => {
		if (!graph || !sessionId || !live || live.state !== "running") return;
		void stopRun(sessionId).catch(() => undefined);
	}, [graph, sessionId, live]);

	const value = useMemo<AssistantState>(
		() => ({
			graph,
			open: open && !!graph,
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
			pick,
			choose,
			live,
			stream: live?.state === "running" ? stream : null,
			running,
			applied,
			markApplied,
			ask,
			stop,
		}),
		[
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
			pick,
			choose,
			live,
			stream,
			running,
			applied,
			markApplied,
			ask,
			stop,
		],
	);

	return (
		<AssistantContext.Provider value={value}>
			{children}
		</AssistantContext.Provider>
	);
}

/**
 * The LLM a new session would think with: the one picked, else the default when
 * it takes tools, else the first that does; the default without tools only
 * when none does, so the refusal says why.
 */
export function nextLlm(
	llms: AssistantLlm[] | undefined,
	pick: LlmPick | null,
): AssistantLlm | undefined {
	if (!llms?.length) return undefined;
	if (pick)
		return llms.find(
			(l) => l.connection_id === pick.connection_id && l.llm === pick.llm,
		);
	return (
		llms.find((l) => l.default && l.tools) ??
		llms.find((l) => l.tools) ??
		llms.find((l) => l.default)
	);
}
