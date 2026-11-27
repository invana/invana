/**
 * Settings › Assistant: a person's own assistant preferences over the install's
 * defaults. For now how long their conversations are kept; each is shown with
 * the install default, whether it is overridden, and a way back to the default.
 */

import { Badge, Button, SectionHeader, SegmentedControl } from "@invana/ui";
import { ErrorAlert, Loading } from "@/app/states";
import {
	FOREVER,
	keepLabel,
	useAssistantPreferences,
	useSetKeepDays,
} from "@/assistant/preferences";

const PRESETS = [7, 30, 90, 365, FOREVER];

export function AssistantSection() {
	const prefs = useAssistantPreferences();
	const save = useSetKeepDays();
	const keep = prefs.data?.keep_days;

	const days = keep ? [...new Set([...PRESETS, keep.value])] : PRESETS;
	days.sort((a, b) => (a === FOREVER ? 1 : b === FOREVER ? -1 : a - b));

	return (
		<div className="space-y-4">
			<SectionHeader title="Assistant" />
			<p className="text-muted-foreground">
				How the assistant works for you. Only you can read your conversations.
			</p>
			{prefs.isPending && <Loading />}
			{prefs.isError && (
				<ErrorAlert error={prefs.error} onRetry={() => void prefs.refetch()} />
			)}
			{keep && (
				<section className="space-y-2 border border-border p-4">
					<div className="flex items-center gap-2">
						<strong>Keep my conversations for</strong>
						<Badge variant="soft" tone={keep.overridden ? "info" : "muted"}>
							{keep.overridden ? "Overridden" : "Default"}
						</Badge>
						<span className="flex-1" />
						<Button
							size="sm"
							variant="ghost"
							disabled={!keep.overridden || save.isPending}
							onClick={() => save.mutate(null)}
						>
							Reset
						</Button>
					</div>
					<SegmentedControl
						size="sm"
						aria-label="Keep my conversations for"
						options={days.map((d) => ({
							value: String(d),
							label: d === FOREVER ? "For ever" : keepLabel(d),
						}))}
						value={String(keep.value)}
						onValueChange={(v) => save.mutate(Number(v))}
					/>
					<p className="text-muted-foreground">
						A conversation is deleted this long after its last turn, with its
						turns and proposals. One with a turn running or a step still waiting
						is left, and steps you accepted stay in the activity record. The
						install default is {keepLabel(keep.default)}.
					</p>
					{save.isError && (
						<ErrorAlert error={save.error} title="That did not save" />
					)}
				</section>
			)}
		</div>
	);
}
