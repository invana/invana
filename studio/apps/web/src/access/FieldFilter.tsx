/**
 * Events' **Field** filter: every field the period's steps carried, in a list that scrolls and is searched by name.
 * Picking the picked field again clears it.
 *
 *     <FieldFilter when={when} value={filters.field} onChange={(f) => set("field", f)} />
 */

import {
	Command,
	CommandEmpty,
	CommandInput,
	CommandItem,
	CommandList,
	FilterChip,
	Popover,
	PopoverContent,
	PopoverTrigger,
} from "@invana/ui";
import { Check } from "lucide-react";
import { useState } from "react";
import { ErrorAlert, Loading } from "@/app/states";
import { type EventWindow, useEventFields } from "./activityQueries";

export function FieldFilter({
	when,
	value,
	onChange,
}: {
	when: EventWindow;
	/** The picked field, `Model.Type.field`; empty for none. */
	value: string;
	onChange: (field: string) => void;
}) {
	const [open, setOpen] = useState(false);
	const fields = useEventFields(when);

	return (
		<Popover open={open} onOpenChange={setOpen}>
			<PopoverTrigger asChild>
				<FilterChip
					label="Field"
					value={value || undefined}
					active={value !== ""}
					onRemove={value ? () => onChange("") : undefined}
				/>
			</PopoverTrigger>
			<PopoverContent align="start" className="w-80 p-0">
				{fields.isPending ? (
					<Loading />
				) : fields.isError ? (
					<ErrorAlert error={fields.error} onRetry={() => fields.refetch()} />
				) : (
					<Command>
						<CommandInput
							aria-label="Find a field"
							placeholder="Find a field"
						/>
						<CommandList className="p-1">
							<CommandEmpty>No field</CommandEmpty>
							{fields.data.map((f) => (
								<CommandItem
									key={f}
									value={f}
									onSelect={() => {
										onChange(f === value ? "" : f);
										setOpen(false);
									}}
								>
									<span className="min-w-0 flex-1 break-all">{f}</span>
									{f === value && <Check aria-hidden />}
								</CommandItem>
							))}
						</CommandList>
					</Command>
				)}
			</PopoverContent>
		</Popover>
	);
}
