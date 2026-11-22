/** The frame around every signed-in page: the wordmark (home) and the user menu. */
import { AppLayoutBase } from "@invana/themes";
import { Link, Outlet } from "react-router";
import { UserMenu } from "./UserMenu";

export function Shell() {
	return (
		<AppLayoutBase
			header={{
				left: (
					<Link to="/" className="px-2 font-semibold">
						Invana
					</Link>
				),
				right: <UserMenu />,
			}}
			main={<Outlet />}
		/>
	);
}
