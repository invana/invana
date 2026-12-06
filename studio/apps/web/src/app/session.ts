/**
 * The one engine client and session for the app.
 *
 * The client asks the session for the token and for refreshes; the session
 * signs in and out through the client. Each holds the other lazily, so either
 * can be created first.
 */
import { createApiClient } from "@invana-studio/api-client";
import { type Auth, createAuth } from "@invana-studio/auth";

/** Where the engine is: its API, and `/mcp` for an MCP client. */
export const baseUrl =
	import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8200";

let session: Auth | undefined;

export const api = createApiClient({
	baseUrl,
	getAccessToken: () => session?.getAccessToken() ?? null,
	refresh: () => session?.refresh() ?? Promise.resolve(false),
});

session = createAuth(api);

export const auth: Auth = session;
