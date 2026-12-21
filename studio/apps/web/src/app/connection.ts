/**
 * Whether the engine can be reached, found out and kept as Exceptions › CO-EX-6 (product docs) has it.
 *
 * A call that failed (no answer, or a `5xx`) is only reported here; nothing is shown until the engine's own health
 * says it is down, so a bug in one call never reads as an outage.
 *
 * | `/health` | `/health/ready` | Outage |
 * |---|---|---|
 * | answers | answers | none: the call failed alone, and shows its own error |
 * | answers | refuses | `database` |
 * | fails, and again 2 s later | — | `engine` |
 *
 * While down it checks again after 10, 20, 30, then every 60 s, at once on **Try now** (which starts the waits again)
 * and when the browser comes back online or the tab is shown. Once both answer it calls `onBack`.
 *
 *     const connection = createConnection({ baseUrl, onBack });
 *     createApiClient({ …, onFailure: connection.report });
 *     connection.get().outage; // null | "engine" | "database"
 */

/** What is down: the engine itself, or the database behind it. */
export type Outage = "engine" | "database";

export interface ConnectionState {
	/** What is down, or null while the engine answers. */
	outage: Outage | null;
	/** A check is running while down. */
	checking: boolean;
	/** A failed call is being checked against the engine's health; nothing is known yet. */
	confirming: boolean;
	/** When the next check runs, in epoch ms; null when none is waiting. */
	retryAt: number | null;
	/** The engine has just come back; true for a few seconds. */
	back: boolean;
}

export interface Connection {
	get: () => ConnectionState;
	subscribe: (listener: () => void) => () => void;
	/** A call failed with no answer or a `5xx`: find out whether the engine is down. */
	report: () => void;
	/** Check at once, and start the waits again from the first. */
	tryNow: () => void;
	/** Resolves once no reported failure is being checked: what the engine's health is, as far as it is known. */
	settled: () => Promise<ConnectionState>;
}

/** The waits between checks while down, the last repeated. */
export const WAITS = [10_000, 20_000, 30_000, 60_000];
/** How long after a failed `/health` it is asked again before the engine counts as down. */
const CONFIRM_AFTER = 2_000;
/** How long one health call may take. */
const CHECK_TIMEOUT = 3_000;
/** How long "Connected again." shows. */
const BACK_FOR = 3_000;
/** After a check that found the engine up, failures this soon after are that call's own. */
const QUIET_AFTER_OK = 5_000;

export function createConnection({
	baseUrl,
	onBack,
	fetch = (input, init) => globalThis.fetch(input, init),
}: {
	/** The engine's origin, as the API client has it. */
	baseUrl: string;
	/** Runs once the engine answers again: restore the session, read the open page again. */
	onBack: () => void;
	/** The network; the browser's `fetch` unless a test passes its own. */
	fetch?: (input: string, init?: RequestInit) => Promise<Response>;
}): Connection {
	let state: ConnectionState = {
		outage: null,
		checking: false,
		confirming: false,
		retryAt: null,
		back: false,
	};
	const listeners = new Set<() => void>();
	const set = (patch: Partial<ConnectionState>) => {
		state = { ...state, ...patch };
		for (const listener of listeners) listener();
	};
	let lastOk = 0;
	let attempt = 0;
	let retryTimer: ReturnType<typeof setTimeout> | undefined;
	let backTimer: ReturnType<typeof setTimeout> | undefined;

	/** Whether `path` answered ok; undefined when it gave no answer at all. */
	const answers = async (path: string): Promise<boolean | undefined> => {
		try {
			const response = await fetch(`${baseUrl}${path}`, {
				signal: AbortSignal.timeout(CHECK_TIMEOUT),
			});
			return response.ok;
		} catch {
			return undefined;
		}
	};

	const check = async (): Promise<Outage | null> => {
		if (!(await answers("/health"))) return "engine";
		const ready = await answers("/health/ready");
		if (ready === undefined) return "engine";
		return ready ? null : "database";
	};

	const down = (outage: Outage) => {
		const wait = WAITS[Math.min(attempt, WAITS.length - 1)];
		attempt += 1;
		clearTimeout(retryTimer);
		retryTimer = setTimeout(() => void retry(), wait);
		set({ outage, checking: false, retryAt: Date.now() + wait, back: false });
	};

	const up = () => {
		attempt = 0;
		lastOk = Date.now();
		clearTimeout(retryTimer);
		clearTimeout(backTimer);
		backTimer = setTimeout(() => set({ back: false }), BACK_FOR);
		set({ outage: null, checking: false, retryAt: null, back: true });
		onBack();
	};

	async function retry() {
		if (state.checking) return;
		clearTimeout(retryTimer);
		set({ checking: true, retryAt: null });
		const outage = await check();
		if (outage) down(outage);
		else up();
	}

	const report = async () => {
		if (
			state.outage ||
			state.confirming ||
			Date.now() - lastOk < QUIET_AFTER_OK
		)
			return;
		set({ confirming: true });
		try {
			let outage = await check();
			if (outage === "engine") {
				await new Promise((resolve) => setTimeout(resolve, CONFIRM_AFTER));
				outage = await check();
			}
			if (outage) down(outage);
			else lastOk = Date.now();
		} finally {
			set({ confirming: false });
		}
	};

	if (typeof window !== "undefined") {
		const now = () => {
			if (state.outage) void retry();
		};
		window.addEventListener("online", now);
		document.addEventListener("visibilitychange", () => {
			if (document.visibilityState === "visible") now();
		});
	}

	return {
		get: () => state,
		subscribe: (listener) => {
			listeners.add(listener);
			return () => listeners.delete(listener);
		},
		report: () => void report(),
		settled: () =>
			new Promise((resolve) => {
				const done = () => {
					if (state.confirming) return false;
					listeners.delete(listener);
					resolve(state);
					return true;
				};
				const listener = () => void done();
				if (!done()) listeners.add(listener);
			}),
		tryNow: () => {
			attempt = 0;
			void retry();
		},
	};
}
