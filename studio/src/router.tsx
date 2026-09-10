import App from "@/App";
import { ProtectedRoute } from "@/components/ProtectedRoute";
import { ErrorPage } from "@/pages/ErrorPage";
import { LoginPage } from "@/pages/auth/LoginPage";
import { GraphCreatePage } from "@/pages/graphs/GraphCreatePage";
import { GraphsListPage } from "@/pages/graphs/GraphsListPage";
import { PlatformEventsPage } from "@/pages/platform/PlatformEventsPage";
import { ProfileSettingsPage } from "@/pages/settings/ProfileSettingsPage";
import { Suspense, lazy } from "react";
import { Navigate, createBrowserRouter } from "react-router-dom";

// Lazy-loaded — the graph page carries the heaviest UI (graph rendering). Lazy
// keeps the auth + settings flows snappy and isolates any canvas-side
// regressions to their own chunk.
const GraphDetailPage = lazy(() =>
	import("@/pages/graphs-detail/GraphDetailPage").then((m) => ({
		default: m.GraphDetailPage,
	})),
);
const LazyFallback = () => (
	<div className="p-8 text-muted-foreground">Loading…</div>
);

export const router = createBrowserRouter([
	// Public auth pages — no shell, no protection. Self-service registration was
	// removed (docs/for-developers/modules/identity-and-access/features/membership.md): accounts are superuser-provisioned, so there is no
	// public /register page — only /login.
	{ path: "/login", element: <LoginPage />, errorElement: <ErrorPage /> },

	// Full-page layouts — own AppLayoutV2, not nested under App shell.
	// Graph-scoped URLs (docs/for-developers/modules/identity-and-access/spec.md). Explorer/Modeller hit the graph-scoped
	// /u/:username/:graphSlug/* surface end-to-end (connection, query, schema,
	// introspect).
	{
		// docs/for-developers/modules/explore/spec.md retired the separate Modeller page — the model is a canvas
		// kind on the one page now. The route is kept as a redirect rather than
		// dropped: it shipped, it is bookmarked, and a 404 would be a worse
		// answer than the panel the bookmark meant.
		path: "u/:username/:graphSlug/modeller",
		element: (
			<Navigate to="../explorer?settings=model" replace relative="path" />
		),
		errorElement: <ErrorPage />,
	},
	{
		path: "u/:username/:graphSlug/explorer",
		element: (
			<ProtectedRoute>
				<Suspense fallback={<LazyFallback />}>
					<GraphDetailPage />
				</Suspense>
			</ProtectedRoute>
		),
		errorElement: <ErrorPage />,
	},
	{
		// No graph "Overview" landing page — the graph root redirects straight
		// into the Explorer, which is the default surface for a graph.
		path: "u/:username/:graphSlug",
		element: <Navigate to="explorer" replace />,
		errorElement: <ErrorPage />,
	},

	// App shell layout — gated by ProtectedRoute.
	{
		path: "/",
		element: (
			<ProtectedRoute>
				<App />
			</ProtectedRoute>
		),
		errorElement: <ErrorPage />,
		children: [
			{ index: true, element: <Navigate to="/graphs" replace /> },
			{ path: "graphs", element: <GraphsListPage /> },
			{ path: "graphs/new", element: <GraphCreatePage /> },
			{ path: "settings/profile", element: <ProfileSettingsPage /> },
			// Platform-admin surfaces (superuser-only — gated inside the page
			// component via a direct user.is_superuser check). Lives under
			// /platform/* to avoid the /admin namespace collision with starlette-admin.
			{ path: "platform/events", element: <PlatformEventsPage /> },

			{ path: "*", element: <ErrorPage /> },
		],
	},
]);
