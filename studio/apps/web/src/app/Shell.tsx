/** The frame around every signed-in page: the wordmark and the user menu. */
import { AppLayoutBase } from "@invana/themes";
import { Outlet } from "react-router";
import { UserMenu } from "./UserMenu";

export function Shell() {
	return (
		<AppLayoutBase
			header={{
				left: <span className="px-2 font-semibold">Invana</span>,
				right: <UserMenu />,
			}}
			main={<Outlet />}
		/>
	);
}
