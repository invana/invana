/**
 * A policy's **History**: every change, newest first, from the engine's `policy_changed` events
 * (`GET /api/policies/{id}/history`): when, who, what (made, changed, attached, detached) and whether it let
 * anything see more.
 *
 *     <HistoryDialog policy={policy} onClose={() => setOpen(false)} />
 */

import {
	Badge,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogHeader,
	DialogTitle,
	Table,
	TableBody,
	TableCell,
	TableHead,
	TableHeader,
	TableRow,
} from "@invana/ui";
import { ago } from "@/app/ago";
import { ErrorAlert, Loading } from "@/app/states";
import { type HistoryRow, type Policy, useHistory } from "./queries";

const CHANGE: Record<string, string> = {
	created: "made",
	changed: "changed its tabs",
	attached: "attached",
	detached: "detached",
	deleted: "deleted",
};

/** What one change did, in words: what it was attached to or detached from, else the change. */
function what(row: HistoryRow): string {
	const side = (row.change === "detached" ? row.before : row.after) as {
		as?: string;
		to?: string;
	} | null;
	const verb = CHANGE[row.change] ?? row.change;
	return side?.to
		? `${verb} as ${side.as === "cap" ? "a cap" : "a job"} · ${side.to}`
		: verb;
}

export function HistoryDialog({
	policy,
	onClose,
}: {
	policy: Policy;
	onClose: () => void;
}) {
	const history = useHistory(policy.id);
	return (
		<Dialog open onOpenChange={(next) => !next && onClose()}>
			<DialogContent className="sm:max-w-2xl">
				<DialogHeader>
					<DialogTitle>History · {policy.name}</DialogTitle>
					<DialogDescription>
						Every change, newest first. A change that lets anything see more
						needed a fresh sign-in.
					</DialogDescription>
				</DialogHeader>
				{history.isPending ? (
					<Loading />
				) : history.isError ? (
					<ErrorAlert error={history.error} onRetry={() => history.refetch()} />
				) : (
					<div className="max-h-96 overflow-auto border">
						<Table>
							<TableHeader>
								<TableRow>
									<TableHead>When</TableHead>
									<TableHead>Who</TableHead>
									<TableHead>What</TableHead>
								</TableRow>
							</TableHeader>
							<TableBody>
								{history.data.map((h) => (
									<TableRow key={`${h.at}-${h.change}`}>
										<TableCell className="text-muted-foreground text-sm">
											{ago(h.at)}
										</TableCell>
										<TableCell>{h.by ?? "—"}</TableCell>
										<TableCell>
											{what(h)}
											{h.showed_more && (
												<Badge
													variant="soft"
													size="sm"
													tone="warning"
													className="ml-2"
												>
													shows more
												</Badge>
											)}
										</TableCell>
									</TableRow>
								))}
							</TableBody>
						</Table>
					</div>
				)}
			</DialogContent>
		</Dialog>
	);
}
