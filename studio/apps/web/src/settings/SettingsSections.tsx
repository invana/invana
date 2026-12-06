/**
 * Extra Settings sections, exported as `web/settings`: an app that composes Studio wraps it in
 * `SettingsSectionsProvider`, and each section is listed after Invana's while its `visible(user)` holds. A section
 * whose `key` is one of Invana's is ignored. Invana's own app provides none, so its Settings is unchanged.
 *
 * ```tsx
 * <SettingsSectionsProvider sections={[{ key: "billing", label: "Billing", icon: CreditCard, element: <Billing />, visible: (user) => user.is_active }]}>
 *   <RouterProvider router={router} />
 * </SettingsSectionsProvider>
 * ```
 */

import type { NavDialogItem } from "@invana/ui";
import type { User } from "@invana-studio/auth";
import { createContext, type ReactNode, useContext } from "react";

/** One extra Settings section: its nav entry, what it draws, and for whom. */
export type SettingsSection = Pick<NavDialogItem, "key" | "label" | "icon"> & {
	element: ReactNode; // what the section draws when open
	visible: (user: User) => boolean; // whether the signed-in person sees it
};

const SettingsSections = createContext<readonly SettingsSection[]>([]);

/** Give the Settings modal below it `sections`, listed after Invana's in the order given. */
export function SettingsSectionsProvider({
	sections,
	children,
}: {
	sections: readonly SettingsSection[];
	children: ReactNode;
}) {
	return (
		<SettingsSections.Provider value={sections}>
			{children}
		</SettingsSections.Provider>
	);
}

/** The extra sections a composing app provided; none in Invana's own app. */
export function useSettingsSections(): readonly SettingsSection[] {
	return useContext(SettingsSections);
}
