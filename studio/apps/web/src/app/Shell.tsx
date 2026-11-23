/**
 * The frame around every signed-in page, on `AppLayoutV2`: the header (the
 * wordmark, the products, the user menu), a left section when the open route
 * names one, the page, and Settings over it.
 *
 * A route names its left section through its `handle`:
 *
 *     { path: "/g/:graph/model", handle: { left: ModelNav }, element: <GlobalModelPage /> }
 */

import { AppLayoutV2 } from "@invana/themes";
import { cn } from "@invana/ui";
import type { ComponentType } from "react";
import { Link, NavLink, Outlet, useMatches } from "react-router";
import { SettingsModal } from "@/settings/SettingsModal";
import { UserMenu } from "./UserMenu";

/** What a route may put in the shell. */
export interface ShellHandle {
	left?: ComponentType;
}

const PRODUCTS = [
	{ to: "/", label: "Home", end: true },
	{ to: "/model", label: "Model", end: false },
];

function Products() {
	return (
		<nav aria-label="Products" className="flex items-center gap-1">
			{PRODUCTS.map((p) => (
				<NavLink
					key={p.to}
					to={p.to}
					end={p.end}
					className={({ isActive }) =>
						cn(
							"rounded-control px-2 py-1 text-muted-foreground hover:text-foreground",
							isActive && "bg-accent text-foreground",
						)
					}
				>
					{p.label}
				</NavLink>
			))}
		</nav>
	);
}

export function Shell() {
	const matches = useMatches();
	const Left = [...matches]
		.reverse()
		.map((m) => (m.handle as ShellHandle | undefined)?.left)
		.find(Boolean);
	return (
		<>
			<AppLayoutV2
				header={{
					left: (
						<div className="flex items-center gap-3">
							<Link to="/" className="px-2 font-semibold">
								Invana
							</Link>
							<Products />
						</div>
					),
					right: <UserMenu />,
				}}
				leftSection={Left ? { content: <Left /> } : undefined}
				mainSection={{ content: <Outlet /> }}
			/>
			<SettingsModal />
		</>
	);
}
