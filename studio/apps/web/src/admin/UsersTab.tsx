/**
 * Admin › Users: every user, by username, a page at a time from the engine, with a search box and Active and Admin
 * filters. **New user** opens a modal; a row's menu sets a password, makes or removes a platform admin, and
 * deactivates or reactivates. The last active platform admin's Remove and Deactivate are disabled with the reason.
 * Each row shows the engine's count of that person's calls, failures and tokens over the last days (`usage`).
 * It shows who people are, never what they own.
 */
import {
	type ColumnDef,
	type RemotePageQuery,
	RemotePaginatedTable,
	type TableFilter,
} from "@invana/tables";
import {
	Badge,
	Button,
	DropdownMenu,
	DropdownMenuContent,
	DropdownMenuItem,
	DropdownMenuTrigger,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { MoreHorizontal, Plus } from "lucide-react";
import { useCallback, useState } from "react";
import { ago } from "@/app/ago";
import { api } from "@/app/session";
import { ErrorAlert } from "@/app/states";
import { type AdminUser, changeUser, useLastAdmin } from "./queries";
import { NewUserDialog, PasswordDialog } from "./UserDialogs";

const FILTERS: TableFilter<AdminUser>[] = [
	{
		id: "active",
		label: "Status",
		single: true,
		options: [
			{ value: "true", label: "Active" },
			{ value: "false", label: "Inactive" },
		],
	},
	{
		id: "admin",
		label: "Role",
		single: true,
		options: [
			{ value: "true", label: "Platform admins" },
			{ value: "false", label: "Everyone else" },
		],
	},
];

const LAST_ADMIN = "The last active platform admin";

/** One page of users from the engine, for the table. */
async function fetchUsers({
	pageIndex,
	pageSize,
	filters,
	search,
	signal,
}: RemotePageQuery) {
	const flag = (id: string) => {
		const v = filters[id]?.[0];
		return v === undefined ? undefined : v === "true";
	};
	const { data, error } = await api.GET("/api/users", {
		params: {
			query: {
				search: search || undefined,
				admin: flag("admin"),
				active: flag("active"),
				offset: pageIndex * pageSize,
				limit: pageSize,
			},
		},
		signal,
	});
	if (error || !data) throw new Error(problemMessage(error));
	return {
		rows: data.users,
		total: data.total,
		days: data.users[0]?.usage?.days ?? null,
	};
}

const count = (n: number) => n.toLocaleString();
const compact = (n: number) =>
	new Intl.NumberFormat(undefined, { notation: "compact" }).format(n);

export function UsersTab() {
	const [version, setVersion] = useState(0);
	const [creating, setCreating] = useState(false);
	const [password, setPassword] = useState<AdminUser | null>(null);
	const [failed, setFailed] = useState<unknown>(null);
	const [days, setDays] = useState<number | null>(null);
	const fetchPage = useCallback(async (query: RemotePageQuery) => {
		const page = await fetchUsers(query);
		setDays(page.days);
		return { rows: page.rows, total: page.total };
	}, []);
	const last = useLastAdmin(version).data;
	const refresh = () => setVersion((v) => v + 1);

	const change = async (
		user: AdminUser,
		body: Parameters<typeof changeUser>[1],
	) => {
		setFailed(null);
		try {
			await changeUser(user.id, body);
			refresh();
		} catch (e) {
			setFailed(e);
		}
	};

	const columns: ColumnDef<AdminUser>[] = [
		{
			id: "user",
			header: "User",
			cell: ({ row }) => (
				<div className="flex flex-col">
					<span className="font-medium">{row.original.display_name}</span>
					<span className="text-muted-foreground">
						@{row.original.username}
					</span>
				</div>
			),
		},
		{ id: "email", header: "Email", cell: ({ row }) => row.original.email },
		{
			id: "role",
			header: "Role",
			cell: ({ row }) =>
				row.original.is_platform_admin ? (
					<Badge variant="soft" tone="info">
						Platform admin
					</Badge>
				) : (
					<span className="text-muted-foreground">—</span>
				),
		},
		{
			id: "status",
			header: "Status",
			cell: ({ row }) => (
				<Badge
					variant="soft"
					tone={row.original.is_active ? "success" : "muted"}
				>
					{row.original.is_active ? "Active" : "Inactive"}
				</Badge>
			),
		},
		{
			id: "last",
			header: "Last sign-in",
			cell: ({ row }) => (
				<span className="text-muted-foreground">
					{row.original.last_login_at
						? ago(row.original.last_login_at)
						: "Never"}
				</span>
			),
		},
		{
			id: "calls",
			header: "Calls",
			cell: ({ row }) => count(row.original.usage?.calls ?? 0),
		},
		{
			id: "failed",
			header: "Failed",
			cell: ({ row }) => (
				<span title={`${count(row.original.usage?.refused ?? 0)} refused`}>
					{count(row.original.usage?.failed ?? 0)}
				</span>
			),
		},
		{
			id: "tokens",
			header: "Tokens in · out",
			cell: ({ row }) => (
				<span className="text-muted-foreground">
					{compact(row.original.usage?.tokens_in ?? 0)} ·{" "}
					{compact(row.original.usage?.tokens_out ?? 0)}
				</span>
			),
		},
		{
			id: "actions",
			header: "",
			cell: ({ row }) => {
				const user = row.original;
				const isLast = user.id === last;
				return (
					<DropdownMenu>
						<DropdownMenuTrigger asChild>
							<Button
								variant="ghost"
								size="icon-xs"
								aria-label={`Actions for ${user.username}`}
							>
								<MoreHorizontal />
							</Button>
						</DropdownMenuTrigger>
						<DropdownMenuContent align="end">
							<DropdownMenuItem onSelect={() => setPassword(user)}>
								Set a password
							</DropdownMenuItem>
							<DropdownMenuItem
								disabled={isLast && user.is_platform_admin}
								onSelect={() =>
									void change(user, {
										is_platform_admin: !user.is_platform_admin,
									})
								}
							>
								{user.is_platform_admin
									? isLast
										? `Remove platform admin · ${LAST_ADMIN}`
										: "Remove platform admin"
									: "Make platform admin"}
							</DropdownMenuItem>
							<DropdownMenuItem
								disabled={isLast && user.is_active}
								onSelect={() =>
									void change(user, { is_active: !user.is_active })
								}
							>
								{user.is_active
									? isLast
										? `Deactivate · ${LAST_ADMIN}`
										: "Deactivate"
									: "Reactivate"}
							</DropdownMenuItem>
						</DropdownMenuContent>
					</DropdownMenu>
				);
			},
		},
	];

	return (
		<div className="flex flex-col gap-3">
			{failed !== null && (
				<ErrorAlert error={failed} title="That didn't work" />
			)}
			{days !== null && (
				<p className="text-muted-foreground">
					Calls, failed (refused in the tooltip) and tokens are the last {days}{" "}
					days.
				</p>
			)}
			<RemotePaginatedTable<AdminUser>
				columns={columns}
				fetchPage={fetchPage}
				refreshKey={version}
				getRowId={(user) => user.id}
				filters={FILTERS}
				noun="users"
				searchPlaceholder="Search by username, email or name"
				enableSorting={false}
				pageSize={50}
				pageSizeOptions={[25, 50, 100, 200]}
				allowCustomPageSize={false}
				emptyState="No user matches."
				toolbar={
					<Button size="sm" onClick={() => setCreating(true)}>
						<Plus /> New user
					</Button>
				}
			/>
			{creating && (
				<NewUserDialog onClose={() => setCreating(false)} onDone={refresh} />
			)}
			{password && (
				<PasswordDialog
					user={password}
					onClose={() => setPassword(null)}
					onDone={refresh}
				/>
			)}
		</div>
	);
}
