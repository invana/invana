/**
 * Settings › Assistant: a person's own assistant preferences over the install's
 * defaults. For now how long their conversations are kept; each is shown with
 * the install default, whether it is overridden, and a way back to the default.
 */

import {
	type FieldConfig,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import { Badge, Button, SectionHeader, SegmentedControl } from "@invana/ui";
import { useEffect } from "react";
import { ErrorAlert, Loading } from "@/app/states";
import {
	FOREVER,
	keepLabel,
	type PreferenceKey,
	useAssistantPreferences,
	useSetPreference,
} from "@/assistant/preferences";
import {
	JOBS,
	type Job,
	type LlmChoice,
	useLlmDefaults,
	useSetLlmDefault,
} from "@/connections/queries";
import { useSettingsRoute } from "./route";

const PRESETS = [7, 30, 90, 365, FOREVER];

export function AssistantSection() {
	const prefs = useAssistantPreferences();
	const set = useSetPreference();
	const settings = useSettingsRoute();
	const save = {
		...set,
		mutate: (value: number | null) => set.mutate({ key: "keep_days", value }),
	};
	const keep = prefs.data?.keep_days;

	const days = keep ? [...new Set([...PRESETS, keep.value])] : PRESETS;
	days.sort((a, b) => (a === FOREVER ? 1 : b === FOREVER ? -1 : a - b));

	return (
		<div className="space-y-4">
			<SectionHeader title="Assistant" />
			<p className="text-muted-foreground">
				How the assistant works for you. Only you can read your conversations.
			</p>
			<Button variant="link" onClick={() => settings.go("conversations")}>
				Open Conversations
			</Button>
			{prefs.isPending && <Loading />}
			{prefs.isError && (
				<ErrorAlert error={prefs.error} onRetry={() => void prefs.refetch()} />
			)}
			{prefs.data && (
				<>
					<NumberRow
						name="max_tokens"
						title="Longest answer"
						unit="tokens"
						about="The most the assistant writes in one step."
						preference={prefs.data.max_tokens}
					/>
					<NumberRow
						name="max_steps"
						title="Most tool calls in a turn"
						unit="calls"
						about="After this many calls the assistant answers with what it has."
						preference={prefs.data.max_steps}
					/>
				</>
			)}
			<DefaultLlms />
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

type Preference = {
	value: number;
	default: number;
	min: number;
	max: number;
	overridden: boolean;
};

/** One number preference: the value, the install default and range beside it, Reset and Save. */
function NumberRow({
	name,
	title,
	unit,
	about,
	preference,
}: {
	name: PreferenceKey;
	title: string;
	unit: string;
	about: string;
	preference: Preference;
}) {
	const save = useSetPreference();
	const form = useForm<FieldValues>({
		defaultValues: { preference: { value: preference.value } },
	});
	const draft = form.watch("preference.value") as number | undefined;
	const number = draft ?? Number.NaN;
	const valid =
		draft !== undefined &&
		Number.isInteger(number) &&
		number >= preference.min &&
		number <= preference.max;

	return (
		<section className="space-y-2 border border-border p-4">
			<div className="flex items-center gap-2">
				<strong>{title}</strong>
				<Badge variant="soft" tone={preference.overridden ? "info" : "muted"}>
					{preference.overridden ? "Overridden" : "Default"}
				</Badge>
				<span className="flex-1" />
				<Button
					size="sm"
					variant="ghost"
					disabled={!preference.overridden || save.isPending}
					onClick={() =>
						save.mutate(
							{ key: name, value: null },
							{
								onSuccess: (d) =>
									form.setValue("preference.value", d[name].value),
							},
						)
					}
				>
					Reset {title}
				</Button>
			</div>
			<Form {...form}>
				<FormField.ObjectField
					control={form.control}
					name="preference"
					fields={[
						{
							name: "value",
							type: "number",
							label: title,
							step: 1,
							description: `${unit} · default ${preference.default} · ${preference.min} to ${preference.max}`,
						},
					]}
					labelPosition="top"
					columns={1}
				/>
			</Form>
			<Button
				size="sm"
				disabled={!valid || number === preference.value || save.isPending}
				onClick={() => save.mutate({ key: name, value: number })}
			>
				Save {title}
			</Button>
			<p className="text-muted-foreground">{about}</p>
			{save.isError && (
				<ErrorAlert error={save.error} title="That did not save" />
			)}
		</section>
	);
}

const NONE = "none";

function choiceKey(choice: LlmChoice): string {
	return `${choice.connection_id}/${choice.llm}`;
}

/** The person's default LLM for each job, picked from the LLMs in use; the engine refuses one the assistant cannot use. */
function DefaultLlms() {
	const defaults = useLlmDefaults();
	const set = useSetLlmDefault();
	const data = defaults.data;
	const form = useForm<FieldValues>({ defaultValues: { llm: {} } });
	// What the engine holds is what the selects show; a reset in code does not save again.
	useEffect(() => {
		if (!data) return;
		form.reset({
			llm: Object.fromEntries(
				(Object.keys(JOBS) as Job[]).map((job) => {
					const choice = data.defaults[job];
					return [job, choice ? choiceKey(choice) : NONE];
				}),
			),
		});
	}, [data, form]);
	const fields: FieldConfig[] = (Object.keys(JOBS) as Job[]).map(
		(job): FieldConfig => ({
			name: job,
			type: "select",
			label: JOBS[job],
			disabled: set.isPending,
			options: [
				{ label: "None", value: NONE },
				...(data?.choices ?? []).map((c) => ({
					label: `${c.llm} · ${c.connection}`,
					value: choiceKey(c),
				})),
			],
		}),
	);
	return (
		<section className="space-y-2 border border-border p-4">
			<strong>Default LLM</strong>
			<p className="text-muted-foreground">
				The LLM each job uses unless a World or an agent picks its own.
			</p>
			{(defaults.error || set.error) && (
				<ErrorAlert
					error={defaults.error ?? set.error}
					title="That did not save"
				/>
			)}
			{data && (
				<Form {...form}>
					<FormField.ObjectField
						control={form.control}
						name="llm"
						fields={fields}
						labelPosition="top"
						columns={2}
						onFieldChange={(job, value) =>
							set.mutate({
								job: job as Job,
								choice:
									data.choices.find((c) => choiceKey(c) === value) ?? null,
							})
						}
					/>
				</Form>
			)}
		</section>
	);
}
