/**
 * The one engine client, session and connection for the app.
 *
 * The client asks the session for the token and for refreshes, and tells the connection of a call that failed; the
 * session signs in and out through the client. Each holds the other lazily, so either can be created first. When the
 * engine answers again after an outage, a session still restoring is restored and the open page reads again, but for
 * the boards already read, which only their Refresh reads again.
 */
import { type ApiClient, createApiClient } from "@invana-studio/api-client";
import { type Auth, createAuth } from "@invana-studio/auth";
import { createConnection } from "./connection";
import { queryClient } from "./query";

/** Where the engine is: its API, and `/mcp` for an MCP client. */
export const baseUrl =
	import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8200";

let session: Auth | undefined;

export const connection = createConnection({
	baseUrl,
	onBack: () => {
		if (session?.store.getState().status === "loading") void session.refresh();
		void queryClient.invalidateQueries();
	},
});

export const api: ApiClient = createApiClient({
	baseUrl,
	getAccessToken: () => session?.getAccessToken() ?? null,
	refresh: () => session?.refresh() ?? Promise.resolve(false),
	onFailure: connection.report,
});

session = createAuth(api);

export const auth: Auth = session;
