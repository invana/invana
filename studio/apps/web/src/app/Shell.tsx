/** The frame around every signed-in page: the wordmark (home), the user menu, and Settings over it. */
import { AppLayoutBase } from "@invana/themes";
import { Link, Outlet } from "react-router";
import { SettingsModal } from "@/settings/SettingsModal";
import { UserMenu } from "./UserMenu";

export function Shell() {
	return (
		<>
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
			<SettingsModal />
		</>
	);
}
