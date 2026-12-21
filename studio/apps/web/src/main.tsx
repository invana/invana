import { ThemeProvider } from "@invana/themes";
import { AuthProvider } from "@invana-studio/auth";
import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router";
import { EngineGate } from "@/app/Disconnected";
import { queryClient } from "@/app/query";
import { routes } from "@/app/routes";
import { auth } from "@/app/session";
import "@/app/index.css";

const root = document.getElementById("root");
if (!root) throw new Error("#root is missing from index.html");
const router = createBrowserRouter(routes);

createRoot(root).render(
	<StrictMode>
		<ThemeProvider defaultTheme="default" defaultMode="system">
			<QueryClientProvider client={queryClient}>
				<AuthProvider auth={auth}>
					<EngineGate>
						<RouterProvider router={router} />
					</EngineGate>
				</AuthProvider>
			</QueryClientProvider>
		</ThemeProvider>
	</StrictMode>,
);
