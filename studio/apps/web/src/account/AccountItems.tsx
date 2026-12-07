/**
 * Extra entries for the account menu, exported as `web/account`: an app that composes Studio wraps it in
 * `AccountItemsProvider`, and each entry shows above the account row while its `visible(user)` holds. Invana's own
 * app provides none, so its menu is unchanged.
 *
 * ```tsx
 * <AccountItemsProvider items={[{ key: "reports", name: "Reports", icon: FileText, to: "/reports", visible: (user) => user.is_active }]}>
 *   <RouterProvider router={router} />
 * </AccountItemsProvider>
 * ```
 */

import type { NavItemConfig } from "@invana/ui";
import type { User } from "@invana-studio/auth";
import { createContext, type ReactNode, useContext } from "react";

/** One extra account-menu entry: what it shows, where it opens, and for whom. */
export type AccountItem = Pick<NavItemConfig, "key" | "name" | "icon"> & {
	to: string; // the path it opens
	visible: (user: User) => boolean; // whether the signed-in person sees it
};

const AccountItems = createContext<readonly AccountItem[]>([]);

/** Give the account menu below it `items`, in the order given. */
export function AccountItemsProvider({
	items,
	children,
}: {
	items: readonly AccountItem[];
	children: ReactNode;
}) {
	return (
		<AccountItems.Provider value={items}>{children}</AccountItems.Provider>
	);
}

/** The extra entries a composing app provided; none in Invana's own app. */
export function useAccountItems(): readonly AccountItem[] {
	return useContext(AccountItems);
}
