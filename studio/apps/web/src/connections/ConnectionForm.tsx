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
 * Storage the install provides has only its name to change.
 *
 * The form is at most 40rem wide, each field with its description under it, in
 * two columns, with Name and the connector's address field across both; on a
 * narrow screen, one. Beside it, the connector's mark,
 * summary, documentation and quick links, from its manifest; on a narrow
 * screen they move below the form.
 */

import {
	type FieldConfig,
	type FieldValues,
	Form,
	FormField,
	useForm,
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
import { connectorIcon } from "@invana-studio/connector-icons";
import { ExternalLink } from "lucide-react";
import { useState } from "react";
import { useProblemWords } from "@/app/Disconnected";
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
	const words = useProblemWords();
	const connector = useConnector(kind);
	const title = connector.data?.title ?? kind;

	return (
		<div className="space-y-5">
			{!connection && (
				<div className="flex items-center gap-3">
					<BrandMark
						name={title}
						src={connectorIcon(kind, connector.data?.icon)}
						size="sm"
					/>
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
					{words(connector.error)}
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
					<BrandMark
						name={connector.title}
						src={connectorIcon(connector.kind, connector.icon)}
						size="lg"
					/>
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
	const words = useProblemWords();
	// The install keeps the settings of the storage it provides.
	const provided = connection?.install_storage === true;
	const fields = provided ? [] : fieldsOf(connector);
	const initial = (f: (typeof fields)[number]) => {
		const raw = f.secret ? "" : String(connection?.config[f.name] ?? f.initial);
		if (f.control === "switch") return raw === "true";
		if (f.control === "number") return raw === "" ? "" : Number(raw);
		return raw;
	};
	const form = useForm<FieldValues>({
		defaultValues: {
			connection: {
				name: connection?.name ?? "",
				readOnly: false,
				...Object.fromEntries(fields.map((f) => [f.name, initial(f)])),
			},
		},
	});
	const held = form.watch("connection") as Record<string, unknown>;
	const name = String(held.name ?? "");
	// Every setting is held as text, whatever its control, as the engine's settings model expects.
	const values: Record<string, string> = Object.fromEntries(
		fields.map((f) => [f.name, String(held[f.name] ?? "")]),
	);
	const fieldConfigs: FieldConfig[] = [
		{
			name: "name",
			type: "text",
			label: "Name",
			placeholder: "airways",
			description: "What this connection is called in Invana.",
			rules: { required: "A connection needs a name." },
			colSpan: 2,
		},
		...fields.map((f): FieldConfig => {
			const base = {
				name: f.name,
				label: f.title,
				description: f.description,
				colSpan: f.name === connector.address_field ? 2 : 1,
				rules:
					f.required && !(f.secret && connection)
						? { required: `${f.title} is required.` }
						: undefined,
			};
			if (f.secret)
				return {
					...base,
					type: "password",
					placeholder:
						connection?.has_secrets && f.secret
							? "Leave empty to keep the saved one"
							: undefined,
				};
			if (f.control === "choice")
				return {
					...base,
					type: "select",
					options: f.options.map((o) => ({ label: o, value: o })),
				};
			if (f.control === "switch")
				return { ...base, type: "boolean", control: "switch" };
			if (f.control === "number") return { ...base, type: "number" };
			return { ...base, type: "text" };
		}),
		// Only a new database connection asks: afterwards its Tools tab holds every switch.
		...(!connection && connector.category === "graph-database"
			? ([
					{
						name: "readOnly",
						type: "boolean",
						control: "switch",
						label: "Read only",
						description:
							"Invana never writes data or schema to this database: loads and edits are off.",
						colSpan: 2,
					},
				] as FieldConfig[])
			: []),
	];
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

	const submit = form.handleSubmit(() => {
		save.mutate(
			{
				id: connection?.id,
				name,
				kind: connector.kind,
				config: provided ? undefined : config(),
				oauthPendingId: connection ? null : pendingId,
				readOnly: connection ? undefined : Boolean(held.readOnly),
			},
			{ onSuccess: (saved) => onSaved(saved.id) },
		);
	});
	const test = () =>
		check.mutate(
			connection && (provided || blankSecrets || oauth)
				? { id: connection.id }
				: { kind: connector.kind, config: config(), oauthPendingId: pendingId },
		);
	const failed = check.data?.ok === false;

	return (
		<Form {...form}>
			<form className="flex min-w-0 flex-col gap-5" onSubmit={submit}>
				<p className="text-muted-foreground">
					{provided
						? "This install provides this storage and keeps its settings: your files are in a folder of your own. To keep them elsewhere, add an S3 connection and pick it under Storage."
						: "Secrets are stored encrypted and never shown again."}
				</p>
				<FormField.ObjectField
					control={form.control}
					name="connection"
					fields={fieldConfigs}
					labelPosition="top"
					columns={2}
					fit="container"
				/>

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
						{words(save.error ?? check.error)}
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
		</Form>
	);
}
