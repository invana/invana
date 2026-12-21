/**
 * The Disconnected state (States › Disconnected, product docs): what Studio shows while the engine can't be reached.
 *
 * | Piece | Shows |
 * |---|---|
 * | `EngineBanner` | the strip above every page in the shell: the outage, the countdown to the next check, **Try now**; `Connected again.` for a moment after |
 * | `EngineGate` | the whole page, when Studio opens while the engine is down and the session cannot be restored yet |
 * | `StaleBadge` | `Stale` at the end of the header's trail while down, for every page: the page keeps what it read |
 * | `useNoAnswerLine` | the words for a call the engine never answered, as far as its health is known |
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
import { isNoAnswer } from "@invana-studio/api-client";
import { useAuth } from "@invana-studio/auth";
import { CircleAlert, CircleCheck } from "lucide-react";
import {
	type ReactNode,
	useEffect,
	useState,
	useSyncExternalStore,
} from "react";
import type { ConnectionState, Outage } from "./connection";
import { connection } from "./session";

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
function useRetryLine(state: ConnectionState): string {
	const seconds = useSecondsLeft(state.retryAt);
	if (state.checking || seconds === null) return "Reconnecting…";
	return `Retrying in ${seconds} s…`;
}

/** Checks at once; disabled, with its reason, while a check runs. */
function TryNow({ checking }: { checking: boolean }) {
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
							onClick={connection.tryNow}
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
					<TryNow checking={state.checking} />
				</span>
			</div>
		</Alert>
	);
}

/** The whole page instead of the app, while the engine is down and the session is still to be restored. */
export function EngineGate({ children }: { children: ReactNode }) {
	const { status } = useAuth();
	const state = useConnection();
	const line = useRetryLine(state);
	if (status !== "loading" || !state.outage) return children;
	return (
		<div
			role="alert"
			className="flex h-screen flex-col items-center justify-center gap-3 p-6 text-center"
		>
			<CircleAlert className="size-8 text-destructive" />
			<h1 className="text-[22px] font-semibold">{TITLE[state.outage]}</h1>
			<p className="text-muted-foreground">{line}</p>
			<TryNow checking={state.checking} />
		</div>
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
 * The words for a failure the engine never answered, or null for any other failure: what the health check says,
 * never more. Checking, then the engine running (the call failed alone) or the engine down (the banner says the rest).
 */
export function useNoAnswerLine(failure: unknown): string | null {
	const { outage, confirming } = useConnection();
	if (!isNoAnswer(failure)) return null;
	if (outage) return TITLE[outage];
	if (confirming) return "That request got no answer. Checking the engine…";
	return "That request failed. The engine is running.";
}
