/**
 * A layout route that renders its children only for a signed-in user.
 *
 * While the session is restoring it shows a spinner; a signed-out visitor goes
 * to `/sign-in`, which sends them back here after they sign in.
 */
import { Spinner } from "@invana/ui";
import { Navigate, Outlet, useLocation } from "react-router";
import { useAuth } from "./AuthProvider";

export const SIGN_IN_PATH = "/sign-in";

export function RequireAuth() {
	const { status } = useAuth();
	const location = useLocation();
	if (status === "loading") {
		return (
			<div className="flex h-screen items-center justify-center">
				<Spinner />
			</div>
		);
	}
	if (status === "signed-out") {
		return <Navigate to={SIGN_IN_PATH} replace state={{ from: location }} />;
	}
	return <Outlet />;
}
