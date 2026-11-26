/**
 * Add a connection of one connector kind, or change one on its Settings tab.
 * The kind comes from the URL, so there is no kind to choose here; Add a
 * connection in the breadcrumb goes back to choose another. The fields come
 * from the connector's settings schema; secret fields are password inputs, and
 * when changing a connection a blank one keeps the stored secret. Check checks
 * the settings without saving them; after a failed check, Save becomes "Save
 * anyway", since a source can be down while it is being set up. A kind that
 * signs in with OAuth shows the sign-in panel, unless its `auth` setting is
 * `key`; unsaved settings are checked and saved with the sign-in it finished.
 *
 * The form is at most 40rem wide, each field with its description under it, in
 * two columns, with Name and the connector's address field across both; on a
 * narrow screen, one. Beside it, the connector's mark,
 * summary, documentation and quick links, from its manifest; on a narrow
 * screen they move below the form.
 */

import {
	Field,
	FieldDescription,
	FieldGroup,
	FieldLabel,
	Input,
	PasswordInput,
	Select,
	SelectContent,
	SelectItem,
	SelectTrigger,
	SelectValue,
	Switch,
} from "@invana/forms";
import {
	BrandMark,
	Button,
	Card,
	CheckResult,
	Eyebrow,
	Link,
	RecordHeader,
	Spinner,
} from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { ExternalLink } from "lucide-react";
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
				<div className="@container">
					<div className="grid items-start gap-8 @4xl:grid-cols-[minmax(0,40rem)_18rem]">
						<Fields
							connector={connector.data}
							connection={connection}
							onSaved={onSaved}
							onCancel={onCancel}
						/>
						<ConnectorAside connector={connector.data} />
					</div>
				</div>
			)}
		</div>
	);
}

/** The connector beside its form: mark, summary, documentation and quick links. */
function ConnectorAside({ connector }: { connector: ConnectorDetail }) {
	return (
		<aside aria-label="About this connector">
			<Card className="flex flex-col gap-4 p-4">
				<div className="flex items-center gap-3">
					<BrandMark name={connector.title} src={connector.icon} size="lg" />
					<span className="min-w-0">
						<span className="block truncate font-medium">
							{connector.title}
						</span>
						<span className="block text-muted-foreground text-sm">
							By {connector.publisher}
						</span>
					</span>
				</div>
				<p className="text-muted-foreground">{connector.summary}</p>
				{connector.docs_url && (
					<Link
						href={connector.docs_url}
						external
						className="inline-flex items-center gap-1.5"
					>
						Documentation
						<ExternalLink aria-hidden className="size-3.5" />
					</Link>
				)}
				{connector.quick_links.length > 0 && (
					<nav aria-label="Quick links" className="flex flex-col gap-2">
						<Eyebrow>Quick links</Eyebrow>
						<ul className="flex flex-col gap-1.5">
							{connector.quick_links.map((link) => (
								<li key={link.url}>
									<Link
										href={link.url}
										external
										variant="quiet"
										className="inline-flex items-center gap-1.5"
									>
										{link.title}
										<ExternalLink aria-hidden className="size-3.5" />
									</Link>
								</li>
							))}
						</ul>
					</nav>
				)}
			</Card>
		</aside>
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
	const oauth = connector.oauth && values.auth !== "key";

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
			connection && (blankSecrets || oauth)
				? { id: connection.id }
				: { kind: connector.kind, config: config(), oauthPendingId: pendingId },
		);
	const failed = check.data?.ok === false;
	const span = "@md/field-group:col-span-2"; // Name and the address field

	return (
		<form className="flex min-w-0 flex-col gap-5" onSubmit={submit}>
			<p className="text-muted-foreground">
				Secrets are stored encrypted and never shown again.
			</p>
			<FieldGroup className="grid gap-5 @md/field-group:grid-cols-2">
				<Field className={span}>
					<FieldLabel htmlFor="connection-name">Name</FieldLabel>
					<Input
						id="connection-name"
						value={name}
						onChange={(e) => setName(e.target.value)}
						placeholder="airways"
						required
					/>
					<FieldDescription>
						What this connection is called in Invana.
					</FieldDescription>
				</Field>
				{fields.map((field) => {
					const id = `connection-${field.name}`;
					const set = (value: string) =>
						setValues((v) => ({ ...v, [field.name]: value }));
					const props = {
						id,
						value: values[field.name],
						onChange: (e: { target: { value: string } }) => set(e.target.value),
						required: field.required && !(field.secret && connection),
						placeholder:
							field.secret && connection?.has_secrets
								? "Leave empty to keep the saved one"
								: undefined,
					};
					return (
						<Field
							key={field.name}
							className={
								field.name === connector.address_field ? span : undefined
							}
						>
							<FieldLabel htmlFor={id}>{field.title}</FieldLabel>
							{field.secret ? (
								<PasswordInput {...props} />
							) : field.control === "choice" ? (
								<Select value={values[field.name]} onValueChange={set}>
									<SelectTrigger id={id}>
										<SelectValue />
									</SelectTrigger>
									<SelectContent>
										{field.options.map((option) => (
											<SelectItem key={option} value={option}>
												{option}
											</SelectItem>
										))}
									</SelectContent>
								</Select>
							) : field.control === "switch" ? (
								<Switch
									id={id}
									checked={values[field.name] === "true"}
									onCheckedChange={(on) => set(String(on))}
								/>
							) : (
								<Input
									{...props}
									type={field.control === "number" ? "number" : undefined}
								/>
							)}
							{field.description && (
								<FieldDescription>{field.description}</FieldDescription>
							)}
						</Field>
					);
				})}
			</FieldGroup>

			{oauth && (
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
