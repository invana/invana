/**
 * Every route in Studio. Pages that need a signed-in user sit under `RequireAuth`.
 * Settings is not a route: it is a modal over any page (`settings/route.ts`).
 * A route that wants a left section names it in its `handle` (`ShellHandle`).
 */
import { RequireAuth, SIGN_IN_PATH, SignInPage } from "@invana-studio/auth";
import { createBrowserRouter, Navigate } from "react-router";
import { DatabasePage } from "@/model/DatabasePage";
import { GlobalModelPage } from "@/model/GlobalModelPage";
import { GraphsPage } from "@/model/GraphsPage";
import { GuardrailsPage } from "@/model/GuardrailsPage";
import { ModelNav } from "@/model/ModelNav";
import { ModelPage } from "@/model/ModelPage";
import { StitchesPage } from "@/model/StitchesPage";
import { TypePage } from "@/model/TypePage";
import { WorldPage } from "@/model/WorldPage";
import { Home } from "./Home";
import { Shell, type ShellHandle } from "./Shell";

const model: ShellHandle = { left: ModelNav };

export const router = createBrowserRouter([
	{ path: SIGN_IN_PATH, element: <SignInPage /> },
	{
		element: <RequireAuth />,
		children: [
			{
				element: <Shell />,
				children: [
					{ index: true, element: <Home /> },
					{ path: "model", element: <GraphsPage /> },
					{
						path: "g/:graph/model",
						handle: model,
						children: [
							{ index: true, element: <GlobalModelPage /> },
							{ path: "database", element: <DatabasePage /> },
							{ path: "stitches", element: <StitchesPage /> },
							{ path: "guardrails", element: <GuardrailsPage /> },
							{ path: "models/:model", element: <ModelPage /> },
							{ path: "models/:model/types/:type", element: <TypePage /> },
							{ path: "worlds/:world", element: <WorldPage /> },
						],
					},
				],
			},
		],
	},
	{ path: "*", element: <Navigate to="/" replace /> },
]);
