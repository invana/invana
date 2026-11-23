/** Every route in Studio. Pages that need a signed-in user sit under `RequireAuth`. */
import { RequireAuth, SIGN_IN_PATH, SignInPage } from "@invana-studio/auth";
import { createBrowserRouter, Navigate } from "react-router";
import { AccessRecordPage } from "@/access/AccessRecordPage";
import { ConnectionPage } from "@/connections/ConnectionPage";
import { Home } from "./Home";
import { Shell } from "./Shell";

export const router = createBrowserRouter([
	{ path: SIGN_IN_PATH, element: <SignInPage /> },
	{
		element: <RequireAuth />,
		children: [
			{
				element: <Shell />,
				children: [
					{ index: true, element: <Home /> },
					{ path: "access", element: <AccessRecordPage /> },
					{ path: "connections/:id", element: <ConnectionPage /> },
				],
			},
		],
	},
	{ path: "*", element: <Navigate to="/" replace /> },
]);
