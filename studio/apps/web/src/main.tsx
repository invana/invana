import { ThemeProvider } from "@invana/themes";
import { AuthProvider } from "@invana-studio/auth";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router";
import { router } from "@/app/routes";
import { auth } from "@/app/session";
import "@/app/index.css";

const root = document.getElementById("root");
if (!root) throw new Error("#root is missing from index.html");

createRoot(root).render(
	<StrictMode>
		<ThemeProvider defaultTheme="default" defaultMode="system">
			<AuthProvider auth={auth}>
				<RouterProvider router={router} />
			</AuthProvider>
		</ThemeProvider>
	</StrictMode>,
);
