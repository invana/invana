/**
 * An on/off switch in a table row, drawn by the form generator with its label hidden: the row says
 * what it is for, and the label (`aria-label`) names it for screen readers. It applies the moment
 * it is flipped, and shows what is saved: a reset in code does not call `onChange`.
 */
import { type FieldValues, Form, FormField, useForm } from "@invana/forms";
import { useEffect } from "react";

export function RowSwitch({
	label,
	checked,
	disabled,
	onChange,
}: {
	label: string;
	checked: boolean;
	disabled?: boolean;
	onChange: (on: boolean) => void;
}) {
	const form = useForm<FieldValues>({
		defaultValues: { row: { on: checked } },
	});
	useEffect(() => {
		form.reset({ row: { on: checked } });
	}, [checked, form]);
	return (
		<Form {...form}>
			<FormField.ObjectField
				control={form.control}
				name="row"
				fields={[
					{
						name: "on",
						type: "boolean",
						control: "switch",
						label,
						hideLabel: true,
						disabled,
					},
				]}
				labelPosition="top"
				columns={1}
				onFieldChange={(_name, on) => onChange(on === true)}
			/>
		</Form>
	);
}
