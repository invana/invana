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
import { useSearchParams } from "react-router";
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
	type SessionDetail,
	stopTurn,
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
	/** Ask; a new conversation starts with `using`, the LLM the composer shows (null: the default); `llm` is named on the answer. */
	ask: (question: string, using: LlmPick | null, llm?: string) => Promise<void>;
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
	const [pageContext, setPageContext] = useState<ContextChip[]>([]);
	const [pick, setPick] = useState<LlmPick | null>(null);
	const [live, setLive] = useState<PanelTurn | null>(null);
	const [stream, setStream] = useState<PatchLog["source"] | null>(null);
	const [applied, setApplied] = useState<Set<string>>(new Set());
	const abort = useRef<AbortController | null>(null);
	const start = useStartSession(graph ?? "");
	const [params, setParams] = useSearchParams();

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

	// `?assistant=<session>` goes back into that conversation: Settings › Conversations links to it.
	useEffect(() => {
		const id = params.get("assistant");
		if (!graph || !id) return;
		openSession(id);
		setOpen(true);
		const rest = new URLSearchParams(params);
		rest.delete("assistant");
		setParams(rest, { replace: true });
	}, [graph, params, setParams, openSession, setOpen]);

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
			// One LLM per session: another LLM is another conversation.
			if (
				current &&
				(current.connection_id !== next.connection_id ||
					current.llm !== next.llm)
			)
				openSession(null);
		},
		[openSession],
	);

	const running = live?.state === "running";

	const ask = useCallback(
		async (question: string, using: LlmPick | null, llm?: string) => {
			if (!graph || running) return;
			const asked = [
				...chips,
				...pageContext.filter(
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
			let id = sessionId;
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
			} else {
				const saved = queryClient.getQueryData<SessionDetail>(
					assistantKeys.session(graph, id),
				);
				n = (saved?.turns.at(-1)?.n ?? 0) + 1;
			}
			const turn: PanelTurn = { ...base, n, state: "running" };
			setLive(turn);
			const log = new PatchLog();
			const [question_, answering] = exchange(turn, llm, NO_LIVE);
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
				} = answer(now, llm, NO_LIVE);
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
		[graph, running, chips, pageContext, sessionId, start, queryClient, page],
	);

	const stop = useCallback(() => {
		if (!graph || !sessionId || !live || live.state !== "running") return;
		void stopTurn(graph, sessionId, live.n).catch(() => undefined);
	}, [graph, sessionId, live]);

	const value = useMemo<AssistantState>(
		() => ({
			graph,
			open: open && !!graph,
			setOpen,
			toggle,
			sessionId,
			openSession,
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
			view,
			showHistory,
			chips,
			addChip,
			removeChip,
			pageContext,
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
