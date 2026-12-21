/**
 * The session: who is signed in, and the access token their requests carry.
 *
 * The access token lives only here, in memory. A reload starts at `loading`
 * and `refresh()` restores the session from the httpOnly refresh cookie, which
 * page scripts cannot read. Calls to `refresh()` made while one is running
 * share it: the engine rotates the cookie on every refresh and treats a second
 * use of the old one as theft, so two at once would sign the user out.
 *
 * Only the engine ends a session: a refresh it answers `401` signs the user out.
 * A refresh with no answer or any other failure keeps the session as it is
 * (still `loading` on a reload), so an engine that is down never signs anyone out.
 *
 * Signing out ends the session here at once, whether or not the engine answers. The refresh cookie is the
 * engine's to revoke (page scripts cannot clear it), so until it has, a revoke is kept pending in storage and
 * the next `refresh()` sends it instead of restoring the session.
 *
 *   const auth = createAuth(api);
 *   await auth.signIn("ada", "…");   // null, or the message to show
 *   auth.store.getState().user;
 */
import {
	type ApiClient,
	type components,
	isNoAnswer,
	problemMessage,
} from "@invana-studio/api-client";
import { createStore, type StoreApi } from "zustand/vanilla";

export type User = components["schemas"]["UserOut"];
type TokenOut = components["schemas"]["TokenOut"];

export interface SessionState {
	status: "loading" | "signed-in" | "signed-out";
	user: User | null;
	accessToken: string | null;
	/** Why the last restore failed while `loading` (not a 401): the engine's problem or the error; null otherwise. */
	failure: unknown;
}

export interface Auth {
	store: StoreApi<SessionState>;
	/** The token to send, or null when signed out. */
	getAccessToken: () => string | null;
	/** Renew the session from the refresh cookie; resolves to whether it worked, and only a `401` signs out. */
	refresh: () => Promise<boolean>;
	/** Sign in; resolves to null, or the message to show (also when the engine gives no answer). */
	signIn: (username: string, password: string) => Promise<string | null>;
	/** End the session here at once, and on the engine now or, if it can't be reached, on the next load. */
	signOut: () => Promise<void>;
	/** Show a changed user, such as a new display name, without signing in again. */
	setUser: (user: User) => void;
}

/** Where a sign-out the engine has not revoked yet is remembered, across reloads. */
const LOGOUT_PENDING = "invana.logout-pending";

/** What `createAuth` keeps a pending sign-out in: the browser's `localStorage` unless a test passes its own. */
export type PendingStore = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export function createAuth(
	api: ApiClient,
	storage: PendingStore | undefined = globalThis.localStorage,
): Auth {
	const store = createStore<SessionState>(() => ({
		status: "loading",
		user: null,
		accessToken: null,
		failure: null,
	}));
	const signedIn = (token: TokenOut) =>
		store.setState({
			status: "signed-in",
			user: token.user,
			accessToken: token.access_token,
			failure: null,
		});
	const signedOut = () =>
		store.setState({
			status: "signed-out",
			user: null,
			accessToken: null,
			failure: null,
		});
	/** A restore that failed for any reason but a 401: kept while loading, so the page can say why and retry. */
	const failed = (failure: unknown) => {
		if (store.getState().status === "loading") store.setState({ failure });
		return false;
	};
	let refreshing: Promise<boolean> | null = null;
	const login = (username: string, password: string) =>
		api.POST("/api/auth/login", { body: { username, password } });

	/** Ask the engine to revoke the refresh cookie; whether it did. Clears the pending mark when it did. */
	const revoke = () =>
		api.POST("/api/auth/logout").then(
			({ response }) => {
				if (response.ok) storage?.removeItem(LOGOUT_PENDING);
				return response.ok;
			},
			() => false,
		);

	return {
		store,
		getAccessToken: () => store.getState().accessToken,
		refresh() {
			refreshing ??= (
				storage?.getItem(LOGOUT_PENDING)
					? revoke().then(() => {
							signedOut();
							return false;
						})
					: api
							.POST("/api/auth/refresh")
							.then(({ data, error, response }) => {
								if (data) {
									signedIn(data);
									return true;
								}
								if (response.status === 401) signedOut();
								else failed(error);
								return false;
							})
							.catch(failed)
			).finally(() => {
				refreshing = null;
			});
			return refreshing;
		},
		async signIn(username, password) {
			let answer: Awaited<ReturnType<typeof login>>;
			try {
				answer = await login(username, password);
			} catch (failure) {
				// The sign-in page sits outside the shell, so it says so itself; no banner is there to.
				if (isNoAnswer(failure)) return "Can't reach the Invana engine.";
				throw failure;
			}
			const { data, error } = answer;
			if (data) {
				storage?.removeItem(LOGOUT_PENDING);
				signedIn(data);
				return null;
			}
			return problemMessage(error);
		},
		setUser: (user) => store.setState({ user }),
		async signOut() {
			storage?.setItem(LOGOUT_PENDING, "1");
			signedOut();
			await revoke();
		},
	};
}
