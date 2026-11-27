/**
 * Holds every signed-in page back until the person has chosen their own password.
 *
 * | Who | Sees |
 * |---|---|
 * | `must_change_password` false | the page asked for |
 * | `must_change_password` true (the operator set the password) | only the change-password form; the engine refuses every other route until it is done |
 */
import { useAuth } from "@invana-studio/auth";
import { Outlet } from "react-router";
import { Password } from "@/settings/ProfileSection";

export function PasswordGate() {
	const { user } = useAuth();
	if (!user?.must_change_password) return <Outlet />;
	return (
		<div className="mx-auto flex min-h-screen w-full max-w-3xl flex-col justify-center gap-4 p-6">
			<h1 className="font-semibold text-xl">Choose your own password</h1>
			<p className="text-muted-foreground">
				The password you signed in with was set for you. Choose a new one to
				continue.
			</p>
			<Password />
		</div>
	);
}
