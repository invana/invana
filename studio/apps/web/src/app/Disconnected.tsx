/**
 * The Disconnected state (States › Disconnected, product docs): what Studio shows while the engine can't be reached.
 *
 * | Piece | Shows |
 * |---|---|
 * | `EngineBanner` | the strip above every page in the shell: the outage, the countdown to the next check, **Try now**; `Connected again.` for a moment after |
 * | `EngineGate` | the whole page, when Studio opens and the session cannot be restored yet: the engine is down, or the restore failed while it runs (retried on the same countdown) |
 * | `StaleBadge` | `Stale` at the end of the header's trail while down, for every page: the page keeps what it read |
 * | `useProblemWords` | the words for any failure; a call the engine never answered says what its health says |
 *
 * When the engine counts as down is the connection's (`connection.ts`); this file only shows it.
 */

import {
	Alert,
	AlertTitle,
	Badge,
	Button,
	Tooltip,
	TooltipContent,
	TooltipProvider,
	TooltipTrigger,
} from "@invana/ui";
import { isNoAnswer, problemMessage } from "@invana-studio/api-client";
import { useAuth } from "@invana-studio/auth";
import { CircleAlert, CircleCheck } from "lucide-react";
import {
	type ReactNode,
	useCallback,
	useEffect,
	useRef,
	useState,
	useSyncExternalStore,
} from "react";
import { type ConnectionState, type Outage, WAITS } from "./connection";
import { auth, connection } from "./session";

const TITLE: Record<Outage, string> = {
	engine: "Can't reach the Invana engine.",
	database: "The engine can't reach its database.",
};

/** Whether the engine can be reached, kept current. */
export function useConnection(): ConnectionState {
	return useSyncExternalStore(connection.subscribe, connection.get);
}

/** Whole seconds until `at`, counting down each second; null when nothing waits. */
function useSecondsLeft(at: number | null): number | null {
	const [now, setNow] = useState(Date.now);
	useEffect(() => {
		if (at === null) return;
		setNow(Date.now());
		const id = setInterval(() => setNow(Date.now()), 1000);
		return () => clearInterval(id);
	}, [at]);
	return at === null ? null : Math.max(0, Math.ceil((at - now) / 1000));
}

/** `Retrying in 8 s…`, or `Reconnecting…` while a check runs. */
function useRetryLine(state: {
	checking: boolean;
	retryAt: number | null;
}): string {
	const seconds = useSecondsLeft(state.retryAt);
	if (state.checking || seconds === null) return "Reconnecting…";
	return `Retrying in ${seconds} s…`;
}

/** Checks at once; disabled, with its reason, while a check runs. */
function TryNow({
	checking,
	onClick,
}: {
	checking: boolean;
	onClick: () => void;
}) {
	return (
		// Its own provider: the banner and the whole page sit outside the shell's.
		<TooltipProvider>
			<Tooltip>
				<TooltipTrigger asChild>
					<span>
						<Button
							variant="outline"
							size="sm"
							disabled={checking}
							onClick={onClick}
						>
							Try now
						</Button>
					</span>
				</TooltipTrigger>
				{checking && <TooltipContent>Reconnecting…</TooltipContent>}
			</Tooltip>
		</TooltipProvider>
	);
}

/** The strip above every page while the engine is down; it cannot be dismissed. */
export function EngineBanner() {
	const state = useConnection();
	const line = useRetryLine(state);
	if (state.back) {
		return (
			<Alert
				tone="info"
				role="status"
				className="rounded-none border-x-0 border-t-0 py-2 [&>svg]:top-2.5"
			>
				<CircleCheck className="size-4" />
				<AlertTitle className="mb-0 leading-6">Connected again.</AlertTitle>
			</Alert>
		);
	}
	if (!state.outage) return null;
	return (
		<Alert
			tone="destructive"
			className="rounded-none border-x-0 border-t-0 py-2 [&>svg]:top-3"
		>
			<CircleAlert className="size-4" />
			<div className="flex items-center gap-3">
				<AlertTitle className="mb-0">{TITLE[state.outage]}</AlertTitle>
				<span className="text-muted-foreground">{line}</span>
				<span className="ml-auto">
					<TryNow checking={state.checking} onClick={connection.tryNow} />
				</span>
			</div>
		</Alert>
	);
}

/** The whole page instead of the app: a title, what went wrong, the countdown and **Try now**. */
function WholePage({
	title,
	detail,
	line,
	checking,
	onTryNow,
}: {
	title: string;
	detail?: string;
	line: string;
	checking: boolean;
	onTryNow: () => void;
}) {
	return (
		<div
			role="alert"
			className="flex h-screen flex-col items-center justify-center gap-3 p-6 text-center"
		>
			<CircleAlert className="size-8 text-destructive" />
			<h1 className="text-[22px] font-semibold">{title}</h1>
			{detail && <p>{detail}</p>}
			<p className="text-muted-foreground">{line}</p>
			<TryNow checking={checking} onClick={onTryNow} />
		</div>
	);
}

/**
 * The whole page while the session cannot be restored: the engine is down (the connection's countdown), or the
 * restore failed while the engine runs (a 5xx), retried here on the same waits until it is restored or answers 401.
 */
export function EngineGate({ children }: { children: ReactNode }) {
	const { status, failure } = useAuth();
	const state = useConnection();
	const line = useRetryLine(state);
	if (status !== "loading") return children;
	if (state.outage)
		return (
			<WholePage
				title={TITLE[state.outage]}
				line={line}
				checking={state.checking}
				onTryNow={connection.tryNow}
			/>
		);
	if (failure) return <RestoreFailed failure={failure} />;
	return children;
}

/** A restore that failed while the engine runs: the engine's words and reference, retried on the outage's waits. */
function RestoreFailed({ failure }: { failure: unknown }) {
	const words = useProblemWords();
	const [round, setRound] = useState(0);
	const [checking, setChecking] = useState(false);
	const [retryAt, setRetryAt] = useState<number | null>(null);
	const wait = useRef(0);
	const retry = useCallback(async (fresh: boolean) => {
		setRetryAt(null);
		setChecking(true);
		await auth.refresh();
		setChecking(false);
		wait.current = fresh ? 0 : wait.current + 1;
		setRound((r) => r + 1);
	}, []);
	// biome-ignore lint/correctness/useExhaustiveDependencies: each round, after a retry that failed, waits once.
	useEffect(() => {
		const ms = WAITS[Math.min(wait.current, WAITS.length - 1)];
		setRetryAt(Date.now() + ms);
		const id = setTimeout(() => void retry(false), ms);
		return () => clearTimeout(id);
	}, [round, retry]);
	const line = useRetryLine({ checking, retryAt });
	return (
		<WholePage
			title="Your session couldn't be restored."
			detail={words(failure)}
			line={line}
			checking={checking}
			onTryNow={() => void retry(true)}
		/>
	);
}

/** `Stale` at the end of the header's trail while the engine is down: whatever the page shows, it read before. */
export function StaleBadge() {
	const { outage } = useConnection();
	if (!outage) return null;
	return (
		<Badge variant="outline" tone="muted">
			Stale
		</Badge>
	);
}

/**
 * Words any failure for where the person works: a call the engine never answered says what the health check says
 * (checking, then the engine running or down), never more; any other failure is `problemMessage`'s. Re-words as the
 * check moves on, so a component shows `words(error)` at render, never a string kept from the moment it failed.
 *
 *     const words = useProblemWords();
 *     {save.isError && <p>{words(save.error)}</p>}
 */
export function useProblemWords(): (failure: unknown) => string {
	const state = useConnection();
	return useCallback((failure: unknown) => wordsFor(state, failure), [state]);
}

/**
 * Words a failure once the engine's health is known, for a place that keeps a string it cannot re-word later (the
 * board's name field): a call with no answer waits for the check already running, so it never says "Checking…".
 */
export async function problemWordsWhenKnown(failure: unknown): Promise<string> {
	if (!isNoAnswer(failure)) return problemMessage(failure);
	return wordsFor(await connection.settled(), failure);
}

/** The engine's health in a line, once a running check settles: running, or what is down. */
export async function healthWhenKnown(): Promise<string> {
	const { outage } = await connection.settled();
	return outage ? TITLE[outage] : "The engine is running.";
}

function wordsFor(state: ConnectionState, failure: unknown): string {
	if (!isNoAnswer(failure)) return problemMessage(failure);
	if (state.outage) return TITLE[state.outage];
	if (state.confirming)
		return "That request got no answer. Checking the engine…";
	return "That request failed. The engine is running.";
}
