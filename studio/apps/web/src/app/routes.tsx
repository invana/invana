/**
 * Every route in Studio. Pages that need a signed-in user sit under `RequireAuth`.
 * Settings is not a route: it is a modal over any page (`settings/route.ts`).
 */
import { RequireAuth, SIGN_IN_PATH, SignInPage } from "@invana-studio/auth";
import { createBrowserRouter, Navigate } from "react-router";
import { Home } from "./Home";
import { Shell } from "./Shell";

export const router = createBrowserRouter([
	{ path: SIGN_IN_PATH, element: <SignInPage /> },
	{
		element: <RequireAuth />,
		children: [
			{
				element: <Shell />,
				children: [{ index: true, element: <Home /> }],
			},
		],
	},
	{ path: "*", element: <Navigate to="/" replace /> },
]);
