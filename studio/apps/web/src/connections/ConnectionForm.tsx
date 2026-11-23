/**
 * Add or edit a connection. The fields come from the connector kind's schema;
 * secret fields are password inputs, and when editing a blank one keeps the
 * stored secret. Test checks the settings without saving them.
 */

import {
	Input,
	Label,
	PasswordInput,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
} from "@invana/forms";
import { Button } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { type FormEvent, useState } from "react";
import { fieldsOf } from "./fields";
import {
	type Connection,
	type ConnectorKind,
	useCheck,
	useConnectorKinds,
	useSaveConnection,
	type Values,
} from "./queries";

export function ConnectionForm({
	connection,
	onDone,
}: {
	connection?: Connection;
	onDone: () => void;
}) {
	const kinds = useConnectorKinds();
	const [kindName, setKindName] = useState(connection?.kind ?? "");
	const kind = kinds.data?.find((k) => k.kind === kindName);

	return (
		<div className="space-y-5">
			<div>
				<h3 className="text-lg font-semibold">
					{connection ? `Edit ${connection.name}` : "Add a connection"}
				</h3>
				<p className="text-muted-foreground">
					Where the source is and how to sign in to it. Secrets are stored
					encrypted and never shown again.
				</p>
			</div>
			<div className="space-y-2">
				<Label htmlFor="connection-kind">Source kind</Label>
				<Select
					value={kindName}
					onValueChange={setKindName}
					disabled={connection !== undefined}
				>
					<SelectTrigger id="connection-kind" className="w-full">
						<SelectValue placeholder="Choose a kind" />
					</SelectTrigger>
					<SelectContent>
						{kinds.data?.map((k) => (
							<SelectItem key={k.kind} value={k.kind}>
								{k.title}
							</SelectItem>
						))}
					</SelectContent>
				</Select>
			</div>
			{kind && (
				<KindFields
					key={kind.kind}
					kind={kind}
					connection={connection}
					onDone={onDone}
				/>
			)}
			{!kind && (
				<Button variant="outline" onClick={onDone}>
					Cancel
				</Button>
			)}
		</div>
	);
}

function KindFields({
	kind,
	connection,
	onDone,
}: {
	kind: ConnectorKind;
	connection?: Connection;
	onDone: () => void;
}) {
	const fields = fieldsOf(kind);
	const [name, setName] = useState(connection?.name ?? "");
	const [values, setValues] = useState<Record<string, string>>(() =>
		Object.fromEntries(
			fields.map((f) => [
				f.name,
				f.secret ? "" : String(connection?.config[f.name] ?? f.initial),
			]),
		),
	);
	const save = useSaveConnection();
	const check = useCheck();

	const config = (): Values =>
		Object.fromEntries(
			fields
				.filter((f) => !(f.secret && connection && values[f.name] === ""))
				.map((f) => [f.name, values[f.name] === "" ? null : values[f.name]]),
		);
	const blankSecrets = fields.some((f) => f.secret && values[f.name] === "");

	const submit = (event: FormEvent) => {
		event.preventDefault();
		save.mutate(
			{ id: connection?.id, name, kind: kind.kind, config: config() },
			{ onSuccess: onDone },
		);
	};
	const test = () =>
		check.mutate(
			connection && blankSecrets
				? { id: connection.id }
				: { kind: kind.kind, config: config() },
		);

	return (
		<form className="space-y-5" onSubmit={submit}>
			<div className="space-y-2">
				<Label htmlFor="connection-name">Name</Label>
				<Input
					id="connection-name"
					value={name}
					onChange={(e) => setName(e.target.value)}
					placeholder="airways"
					required
				/>
			</div>
			{fields.map((field) => {
				const id = `connection-${field.name}`;
				const props = {
					id,
					value: values[field.name],
					onChange: (e: { target: { value: string } }) =>
						setValues((v) => ({ ...v, [field.name]: e.target.value })),
					required: field.required && !(field.secret && connection),
					placeholder:
						field.secret && connection?.has_secrets
							? "Leave empty to keep the saved one"
							: field.description,
				};
				return (
					<div key={field.name} className="space-y-2">
						<Label htmlFor={id}>{field.title}</Label>
						{field.secret ? <PasswordInput {...props} /> : <Input {...props} />}
					</div>
				);
			})}

			{check.data && (
				<p className={check.data.ok ? "text-primary" : "text-destructive"}>
					{check.data.ok
						? `Connected${check.data.version ? ` to ${check.data.version}` : ""} in ${check.data.latency_ms} ms.`
						: `Could not connect: ${check.data.error}`}
				</p>
			)}
			{(save.error || check.error) && (
				<p role="alert" className="text-destructive">
					{problemMessage(save.error ?? check.error)}
				</p>
			)}

			<div className="flex justify-end gap-2">
				<Button type="button" variant="outline" onClick={onDone}>
					Cancel
				</Button>
				<Button
					type="button"
					variant="secondary"
					onClick={test}
					disabled={check.isPending}
				>
					{check.isPending ? "Testing…" : "Test"}
				</Button>
				<Button type="submit" disabled={save.isPending}>
					{save.isPending ? "Saving…" : "Save"}
				</Button>
			</div>
		</form>
	);
}
