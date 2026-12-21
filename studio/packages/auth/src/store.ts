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
 *   const auth = createAuth(api);
 *   await auth.signIn("ada", "…");   // null, or the message to show
 *   auth.store.getState().user;
 */
import {
	type ApiClient,
	type components,
	problemMessage,
} from "@invana-studio/api-client";
import { createStore, type StoreApi } from "zustand/vanilla";

export type User = components["schemas"]["UserOut"];
type TokenOut = components["schemas"]["TokenOut"];

export interface SessionState {
	status: "loading" | "signed-in" | "signed-out";
	user: User | null;
	accessToken: string | null;
}

export interface Auth {
	store: StoreApi<SessionState>;
	/** The token to send, or null when signed out. */
	getAccessToken: () => string | null;
	/** Renew the session from the refresh cookie; resolves to whether it worked, and only a `401` signs out. */
	refresh: () => Promise<boolean>;
	/** Sign in; resolves to null, or the message to show. */
	signIn: (username: string, password: string) => Promise<string | null>;
	/** End the session here and on the engine. */
	signOut: () => Promise<void>;
	/** Show a changed user, such as a new display name, without signing in again. */
	setUser: (user: User) => void;
}

export function createAuth(api: ApiClient): Auth {
	const store = createStore<SessionState>(() => ({
		status: "loading",
		user: null,
		accessToken: null,
	}));
	const signedIn = (token: TokenOut) =>
		store.setState({
			status: "signed-in",
			user: token.user,
			accessToken: token.access_token,
		});
	const signedOut = () =>
		store.setState({ status: "signed-out", user: null, accessToken: null });
	let refreshing: Promise<boolean> | null = null;

	return {
		store,
		getAccessToken: () => store.getState().accessToken,
		refresh() {
			refreshing ??= api
				.POST("/api/auth/refresh")
				.then(({ data, response }) => {
					if (data) signedIn(data);
					else if (response.status === 401) signedOut();
					return data !== undefined;
				})
				.catch(() => false)
				.finally(() => {
					refreshing = null;
				});
			return refreshing;
		},
		async signIn(username, password) {
			const { data, error } = await api.POST("/api/auth/login", {
				body: { username, password },
			});
			if (data) {
				signedIn(data);
				return null;
			}
			return problemMessage(error);
		},
		setUser: (user) => store.setState({ user }),
		async signOut() {
			await api.POST("/api/auth/logout");
			signedOut();
		},
	};
}
