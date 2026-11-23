/**
 * Add a connection of one connector kind, or change one on its Settings tab.
 * The kind comes from the URL, so there is no kind to choose here; Add a
 * connection in the breadcrumb goes back to choose another. The fields come
 * from the connector's settings schema; secret fields are password inputs, and
 * when changing a connection a blank one keeps the stored secret. Check checks
 * the settings without saving them; after a failed check, Save becomes "Save
 * anyway", since a source can be down while it is being set up. A kind that
 * signs in with OAuth shows the sign-in panel; unsaved settings are checked and
 * saved with the sign-in it finished.
 */

import { Input, Label, PasswordInput } from "@invana/forms";
import {
	BrandMark,
	Button,
	CheckResult,
	RecordHeader,
	Spinner,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { type FormEvent, useState } from "react";
import { fieldsOf } from "./fields";
import {
	type Connection,
	type ConnectorDetail,
	useCheck,
	useConnector,
	useSaveConnection,
	type Values,
} from "./queries";
import { SignInPanel } from "./SignInPanel";
import { ms } from "./status";

export function ConnectionForm({
	kind,
	connection,
	onSaved,
	onCancel,
	onBack,
	onChange,
}: {
	kind: string;
	/** Given, the form changes it, without a header of its own. */
	connection?: Connection;
	onSaved: (id: string) => void;
	onCancel: () => void;
	/** Back to the connections, from the breadcrumb of a new one. */
	onBack?: () => void;
	/** Back to choose another connector, from the breadcrumb of a new one. */
	onChange?: () => void;
}) {
	const connector = useConnector(kind);
	const title = connector.data?.title ?? kind;

	return (
		<div className="space-y-5">
			{!connection && (
				<div className="flex items-center gap-3">
					<BrandMark name={title} src={connector.data?.icon} size="sm" />
					<RecordHeader
						variant="page"
						className="flex-1 px-0"
						crumbs={[
							{ label: "Connections", onClick: onBack },
							{ label: "Add a connection", onClick: onChange },
							title,
						]}
					/>
				</div>
			)}
			{connector.isError ? (
				<p role="alert" className="text-destructive">
					{problemMessage(connector.error)}
				</p>
			) : connector.isPending ? (
				<div className="flex justify-center p-8">
					<Spinner />
				</div>
			) : (
				<Fields
					connector={connector.data}
					connection={connection}
					onSaved={onSaved}
					onCancel={onCancel}
				/>
			)}
		</div>
	);
}

function Fields({
	connector,
	connection,
	onSaved,
	onCancel,
}: {
	connector: ConnectorDetail;
	connection?: Connection;
	onSaved: (id: string) => void;
	onCancel: () => void;
}) {
	const fields = fieldsOf(connector);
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
	const [pendingId, setPendingId] = useState<string | null>(null);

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
			{
				id: connection?.id,
				name,
				kind: connector.kind,
				config: config(),
				oauthPendingId: connection ? null : pendingId,
			},
			{ onSuccess: (saved) => onSaved(saved.id) },
		);
	};
	const test = () =>
		check.mutate(
			connection && (blankSecrets || connector.oauth)
				? { id: connection.id }
				: { kind: connector.kind, config: config(), oauthPendingId: pendingId },
		);
	const failed = check.data?.ok === false;

	return (
		<form className="space-y-5" onSubmit={submit}>
			<p className="text-muted-foreground">
				{connector.summary} Secrets are stored encrypted and never shown again.
			</p>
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

			{connector.oauth && (
				<SignInPanel
					kind={connector.kind}
					url={values.url ?? ""}
					connection={connection}
					onSignedIn={setPendingId}
				/>
			)}

			{(check.isPending || check.data) && (
				<CheckResult
					status={
						check.isPending ? "checking" : check.data?.ok ? "ok" : "failed"
					}
					details={
						check.data?.ok
							? [
									check.data.version,
									check.data.latency_ms != null && ms(check.data.latency_ms),
								]
							: undefined
					}
					error={check.data?.error}
				/>
			)}
			{(save.error || check.error) && (
				<p role="alert" className="text-destructive">
					{problemMessage(save.error ?? check.error)}
				</p>
			)}

			<div className="flex justify-end gap-2">
				<Button type="button" variant="outline" onClick={onCancel}>
					Cancel
				</Button>
				<Button
					type="button"
					variant="secondary"
					onClick={test}
					disabled={check.isPending}
				>
					{check.isPending ? "Checking…" : "Check"}
				</Button>
				<Button type="submit" disabled={save.isPending}>
					{save.isPending ? "Saving…" : failed ? "Save anyway" : "Save"}
				</Button>
			</div>
		</form>
	);
}
