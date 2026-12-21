/**
 * The typed engine client, with the session handled for every call.
 *
 * Each request carries the current access token and the browser's cookies. A
 * 401 triggers one refresh — concurrent 401s share it — and the request is
 * retried once with the new token. Calls to `/api/auth/*` are never retried,
 * so a failed sign-in or refresh is returned as it is. A call that gets no
 * answer, or a `5xx`, is told to `onFailure`; what it means (one broken call or
 * an engine that is down) is the caller's to find out. A call with no answer
 * throws `NoAnswerError`.
 *
 *   const api = createApiClient({ baseUrl, getAccessToken, refresh, onFailure });
 *   const { data, error } = await api.GET("/api/auth/me");
 */
import createClient, { type Client } from "openapi-fetch";
import type { paths } from "./schema";

export type ApiClient = Client<paths>;

export interface ApiClientOptions {
	/** The engine's origin, such as `http://localhost:8200`. */
	baseUrl: string;
	/** The access token to send, or null when signed out. */
	getAccessToken: () => string | null;
	/** Renew the access token; resolves to whether it worked. */
	refresh: () => Promise<boolean>;
	/** Told of every call that got no answer or a `5xx`; not of one the caller aborted. */
	onFailure?: () => void;
	/** The network; the browser's `fetch` unless a test passes its own. */
	fetch?: (request: Request) => Promise<Response>;
}

const AUTH_PATH = "/api/auth/";

/** A call the engine never answered (network down, timed out, refused): thrown in place of the browser's error. */
export class NoAnswerError extends Error {
	/** The engine's id for the request, when it had begun answering (a stream that broke off): its reference. */
	readonly request_id?: string;

	constructor(cause: unknown, requestId?: string | null) {
		super(cause instanceof Error ? cause.message : String(cause), { cause });
		this.name = "NoAnswerError";
		if (requestId) this.request_id = requestId;
	}
}

/** Whether a failure is a call the engine never answered. */
export function isNoAnswer(failure: unknown): failure is NoAnswerError {
	return failure instanceof NoAnswerError;
}

/**
 * The client for Studio's `paths`, or for another schema's (`createApiClient<TheirPaths>(…)`) when an app that
 * composes Studio calls routes of its own with the same session.
 */
export function createApiClient<P extends {} = paths>(
	options: ApiClientOptions,
): Client<P> {
	const network = options.fetch ?? ((request: Request) => fetch(request));
	let refreshing: Promise<boolean> | null = null;

	const refreshOnce = (): Promise<boolean> => {
		refreshing ??= options.refresh().finally(() => {
			refreshing = null;
		});
		return refreshing;
	};

	const send = async (request: Request): Promise<Response> => {
		const headers = new Headers(request.headers);
		const token = options.getAccessToken();
		if (token) headers.set("Authorization", `Bearer ${token}`);
		try {
			const response = await network(
				new Request(request, { headers, credentials: "include" }),
			);
			if (response.status >= 500) options.onFailure?.();
			return response;
		} catch (error) {
			if (request.signal.aborted) throw error;
			options.onFailure?.();
			throw new NoAnswerError(error);
		}
	};

	const sessionFetch = async (request: Request): Promise<Response> => {
		const response = await send(request.clone());
		const isAuthCall = new URL(request.url).pathname.startsWith(AUTH_PATH);
		if (response.status !== 401 || isAuthCall) return response;
		return (await refreshOnce()) ? send(request) : response;
	};

	return createClient<P>({
		baseUrl: options.baseUrl,
		fetch: sessionFetch,
	});
}
