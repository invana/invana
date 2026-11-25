/**
 * Add what the person is looking at to the assistant: a chip above its
 * composer, and the panel opens. Once added, the button says so.
 *
 *     <AddToAssistant chip={{ kind: "type", ref: "Air/1", label: "Air.airport" }} icon />
 */
import { Button } from "@invana/ui";
import { Check, Sparkles } from "lucide-react";
import { useAssistant } from "./AssistantProvider";
import { type ContextChip, chipId } from "./conversation";

export function AddToAssistant({
	chip,
	icon = false,
}: {
	chip: ContextChip;
	/** An icon button, for a card's header. */
	icon?: boolean;
}) {
	const assistant = useAssistant();
	const added = assistant.chips.some((c) => chipId(c) === chipId(chip));
	const label = added
		? `${chip.label} is in the assistant`
		: `Add ${chip.label} to the assistant`;
	return icon ? (
		<Button
			variant="ghost"
			size="icon-xs"
			aria-label={label}
			title={label}
			disabled={added}
			onClick={() => assistant.addChip(chip)}
		>
			{added ? <Check /> : <Sparkles />}
		</Button>
	) : (
		<Button
			variant="ghost"
			size="sm"
			disabled={added}
			title={label}
			onClick={() => assistant.addChip(chip)}
		>
			{added ? <Check /> : <Sparkles />}
			{added ? "In the assistant" : "Add to assistant"}
		</Button>
	);
}
