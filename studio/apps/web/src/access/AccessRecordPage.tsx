/**
 * The access record: every security event, newest first, for admins.
 *
 * A member who opens it sees the engine's refusal; the user menu only offers it
 * to admins.
 */

import {
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import {
	Badge,
	Button,
	Spinner,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { type components, problemMessage } from "@invana-studio/api-client";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "@/app/session";

type Action = components["schemas"]["AccessAction"];

const ACTIONS: Record<Action, string> = {
	sign_in: "Signed in",
	sign_in_failed: "Sign-in failed",
	sign_out: "Signed out",
	refresh_reused: "Session token reused",
	api_key_created: "API key created",
	api_key_revoked: "API key revoked",
	access_denied: "Access denied",
	connection_created: "Connection added",
	connection_updated: "Connection changed",
	connection_deleted: "Connection deleted",
	data_read: "Data read",
};

const ALL = "all";
const time = new Intl.DateTimeFormat(undefined, {
	dateStyle: "medium",
	timeStyle: "medium",
});

export function AccessRecordPage() {
	const [action, setAction] = useState<Action | typeof ALL>(ALL);
	const events = useInfiniteQuery({
		queryKey: ["access-events", action],
		initialPageParam: undefined as string | undefined,
		queryFn: async ({ pageParam }) => {
			const { data, error } = await api.GET("/api/access/events", {
				params: {
					query: {
						action: action === ALL ? undefined : action,
						before: pageParam,
					},
				},
			});
			if (error || !data) throw error;
			return data;
		},
		getNextPageParam: (page) => page.next_before ?? undefined,
	});
	const rows = events.data?.pages.flatMap((page) => page.events) ?? [];

	return (
		<div className="mx-auto flex h-full max-w-7xl flex-col gap-4 overflow-auto p-6">
			<header className="flex items-end justify-between gap-4">
				<div>
					<h1 className="text-2xl font-semibold">Access record</h1>
					<p className="text-muted-foreground">
						Every sign-in, sign-out, key and connection change, data read and
						refusal, newest first.
					</p>
				</div>
				<Select
					value={action}
					onValueChange={(value) => setAction(value as Action | typeof ALL)}
				>
					<SelectTrigger className="w-56" aria-label="Action">
						<SelectValue />
					</SelectTrigger>
					<SelectContent>
						<SelectItem value={ALL}>All actions</SelectItem>
						{Object.entries(ACTIONS).map(([value, label]) => (
							<SelectItem key={value} value={value}>
								{label}
							</SelectItem>
						))}
					</SelectContent>
				</Select>
			</header>

			{events.isError ? (
				<p role="alert" className="text-destructive">
					{problemMessage(events.error)}
				</p>
			) : events.isPending ? (
				<div className="flex justify-center p-10">
					<Spinner />
				</div>
			) : (
				<div className="rounded-lg border border-border">
					<Table>
						<TableHeader>
							<TableRow>
								<TableHead>When</TableHead>
								<TableHead>Action</TableHead>
								<TableHead>Outcome</TableHead>
								<TableHead>User</TableHead>
								<TableHead>Via</TableHead>
								<TableHead>Address</TableHead>
								<TableHead>Request</TableHead>
							</TableRow>
						</TableHeader>
						<TableBody>
							{rows.length === 0 && (
								<TableRow>
									<TableCell colSpan={7} className="text-muted-foreground">
										Nothing recorded yet.
									</TableCell>
								</TableRow>
							)}
							{rows.map((event) => (
								<TableRow key={event.id}>
									<TableCell className="whitespace-nowrap">
										{time.format(new Date(event.occurred_at))}
									</TableCell>
									<TableCell>{ACTIONS[event.action]}</TableCell>
									<TableCell>
										<Badge
											variant="soft"
											tone={
												event.outcome === "allowed" ? "success" : "destructive"
											}
										>
											{event.outcome}
										</Badge>
									</TableCell>
									<TableCell>{event.username ?? "—"}</TableCell>
									<TableCell className="text-muted-foreground">
										{event.via ?? "—"}
									</TableCell>
									<TableCell className="text-muted-foreground">
										{event.ip ?? "—"}
									</TableCell>
									<TableCell
										className="font-mono text-muted-foreground"
										title={event.request_id}
									>
										{event.request_id.slice(-8)}
									</TableCell>
								</TableRow>
							))}
						</TableBody>
					</Table>
				</div>
			)}

			{events.hasNextPage && (
				<Button
					variant="outline"
					className="self-center"
					disabled={events.isFetchingNextPage}
					onClick={() => void events.fetchNextPage()}
				>
					{events.isFetchingNextPage ? "Loading…" : "Load more"}
				</Button>
			)}
		</div>
	);
}
