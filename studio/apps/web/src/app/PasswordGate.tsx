/**
 * Holds every signed-in page back until the person has chosen their own password.
 *
 * | Who | Sees |
 * |---|---|
 * | `must_change_password` false | the page asked for |
 * | `must_change_password` true (the operator set the password) | the Welcome wizard, ending in the change-password form; the engine refuses every other route until it is done |
 */
import { useAuth } from "@invana-studio/auth";
import { Outlet } from "react-router";
import { Welcome } from "@/welcome/Welcome";

export function PasswordGate() {
	const { user } = useAuth();
	if (!user?.must_change_password) return <Outlet />;
	return <Welcome />;
}
