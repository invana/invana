/**
 * Puts the session in React context and restores it once on load.
 *
 *   <AuthProvider auth={auth}>…</AuthProvider>
 *   const { status, user, signIn, signOut } = useAuth();
 */
import {
	createContext,
	type ReactNode,
	useContext,
	useEffect,
	useMemo,
} from "react";
import { useStore } from "zustand";
import type { Auth, SessionState } from "./store";

const AuthContext = createContext<Auth | null>(null);

export function AuthProvider({
	auth,
	children,
}: {
	auth: Auth;
	children: ReactNode;
}) {
	useEffect(() => {
		if (auth.store.getState().status === "loading") void auth.refresh();
	}, [auth]);
	return <AuthContext value={auth}>{children}</AuthContext>;
}

export function useAuth(): SessionState &
	Pick<Auth, "signIn" | "signOut" | "setUser"> {
	const auth = useContext(AuthContext);
	if (!auth) throw new Error("useAuth needs an <AuthProvider> above it");
	const state = useStore(auth.store);
	return useMemo(
		() => ({
			...state,
			signIn: auth.signIn,
			signOut: auth.signOut,
			setUser: auth.setUser,
		}),
		[state, auth],
	);
}

/** What the signed-in user's role lets Studio offer: admin screens, and modelling (Modellers and Admins). */
export function useRole(): { isAdmin: boolean; canModel: boolean } {
	const { user } = useAuth();
	const isAdmin = user?.role === "admin";
	return { isAdmin, canModel: isAdmin || user?.role === "modeller" };
}
