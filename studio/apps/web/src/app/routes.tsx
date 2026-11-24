/**
 * Every route in Studio. Pages that need a signed-in user sit under `RequireAuth`.
 * Settings is not a route: it is a modal over any page (`settings/route.ts`).
 * A route names its left columns and its crumbs in its `handle` (`ShellHandle`).
 */
import { RequireAuth, SIGN_IN_PATH, SignInPage } from "@invana-studio/auth";
import { createBrowserRouter, Navigate } from "react-router";
import { DatabasePage } from "@/model/DatabasePage";
import { GlobalModelPage } from "@/model/GlobalModelPage";
import { GraphsPage } from "@/model/GraphsPage";
import { GuardrailsPage } from "@/model/GuardrailsPage";
import { ModelPage } from "@/model/ModelPage";
import { StitchesPage } from "@/model/StitchesPage";
import { useModelNavVertical, useModelTreeView } from "@/model/shell";
import { TypePage } from "@/model/TypePage";
import { WorldPage } from "@/model/WorldPage";
import { Home } from "./Home";
import { Shell, type ShellHandle } from "./Shell";

const model: ShellHandle = {
	navVertical: useModelNavVertical,
	treeView: useModelTreeView,
};
const crumb = (...labels: string[]): ShellHandle => ({ crumb: () => labels });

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
							{
								index: true,
								handle: crumb("Global model"),
								element: <GlobalModelPage />,
							},
							{
								path: "database",
								handle: crumb("Database"),
								element: <DatabasePage />,
							},
							{
								path: "stitches",
								handle: crumb("Stitches"),
								element: <StitchesPage />,
							},
							{
								path: "guardrails",
								handle: crumb("Guardrails"),
								element: <GuardrailsPage />,
							},
							{
								path: "models/:model",
								handle: {
									crumb: (p) => ["Models", p.model ?? ""],
								} satisfies ShellHandle,
								element: <ModelPage />,
							},
							{
								path: "models/:model/types/:type",
								handle: {
									crumb: (p) => ["Models", p.model ?? "", p.type ?? ""],
								} satisfies ShellHandle,
								element: <TypePage />,
							},
							{
								path: "worlds/:world",
								handle: {
									crumb: (p) => ["Worlds", p.world ?? ""],
								} satisfies ShellHandle,
								element: <WorldPage />,
							},
						],
					},
				],
			},
		],
	},
	{ path: "*", element: <Navigate to="/" replace /> },
]);
