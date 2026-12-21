/**
 * A tool request (a call its job sets to **Ask**) as the kit's approval card, decided here through the
 * engine: **Approve once**, **Approve for this conversation** or **Deny**. The turn it waited in carries on
 * as a stream; its events go to `onEvent`, and `onSettled` runs when it ends.
 *
 *     <RequestCard request={request} onEvent={draw} onSettled={() => run.refetch()} />
 *
 * Decided, the card says what happened at once while the turn streams on.
 */

import { ApprovalCard } from "@invana/ui";
import { useState } from "react";
import { useProblemWords } from "@/app/Disconnected";
import { approvalOf, type PanelRequest } from "@/assistant/conversation";
import { decideRequest, type Reply, type TurnEvent } from "@/assistant/queries";

export function RequestCard({
	request,
	onEvent,
	onSettled,
}: {
	request: PanelRequest;
	onEvent?: (event: TurnEvent) => void;
	onSettled?: () => void;
}) {
	const words = useProblemWords();
	const [decided, setDecided] = useState<PanelRequest | null>(null);
	const [busy, setBusy] = useState(false);
	const [error, setError] = useState<unknown>(null);
	const shown = decided ?? request;
	const card = approvalOf(shown);

	const decide = async (reply: Reply) => {
		setBusy(true);
		setError(null);
		setDecided({
			...request,
			state: reply === "deny" ? "denied" : "approved",
			scope: reply === "deny" ? null : reply,
			decided_at: new Date().toISOString(),
		});
		try {
			for await (const e of decideRequest(
				request.id,
				reply,
				new AbortController().signal,
			))
				onEvent?.(e);
		} catch (e) {
			setDecided(null);
			setError(e);
		} finally {
			setBusy(false);
			onSettled?.();
		}
	};

	return (
		<div className="flex flex-col gap-2">
			<ApprovalCard
				tool={card.tool}
				verb={card.verb}
				destructive={card.destructive}
				reason={card.reason}
				args={card.args}
				state={shown.state ?? "pending"}
				note={card.note}
				outcome={card.outcome}
				busy={busy}
				onApproveOnce={() => decide("once")}
				onApproveSession={() => decide("session")}
				onDeny={() => decide("deny")}
			/>
			{error != null && (
				<p role="alert" className="text-destructive text-sm">
					{words(error)}
				</p>
			)}
		</div>
	);
}
