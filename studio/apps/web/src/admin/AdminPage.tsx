/**
 * The platform admin's page at `/admin`, outside Settings: **Users** and **Access record**, each its own address
 * (`/admin`, `/admin/access`). It is reached from the account area, only for a platform admin; anyone else gets the
 * not-found page. It reads and changes people, never what they own.
 */
import { Tabs, TabsList, TabsTrigger } from "@invana/ui";
import { useAuth } from "@invana-studio/auth";
import { useNavigate } from "react-router";
import { PageTitle } from "@/app/PageTitle";
import { NotFound } from "@/app/states";
import { AccessTab } from "./AccessTab";
import { UsersTab } from "./UsersTab";

export function AdminPage({ tab }: { tab: "users" | "access" }) {
	const { user } = useAuth();
	const navigate = useNavigate();
	if (!user?.is_platform_admin)
		return <NotFound thing="Page" backTo="/" backLabel="Back to Home" />;
	return (
		<div className="flex h-full flex-col gap-4 overflow-auto p-6">
			<PageTitle
				title="Admin"
				lead="The people on this install and the install's access record. Never what they own."
			/>
			<Tabs
				value={tab}
				onValueChange={(next) =>
					navigate(next === "users" ? "/admin" : "/admin/access")
				}
			>
				<TabsList className="w-full justify-start">
					<TabsTrigger value="users">Users</TabsTrigger>
					<TabsTrigger value="access">Access record</TabsTrigger>
				</TabsList>
			</Tabs>
			{tab === "users" ? <UsersTab /> : <AccessTab />}
		</div>
	);
}
