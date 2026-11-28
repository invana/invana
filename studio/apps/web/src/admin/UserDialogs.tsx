/**
 * The Admin page's two modals: **New user** (username, email, display name, a starting password, Make platform
 * admin) and **Set a password** for one person. The person changes a password set here at their next sign-in.
 */
import {
	type FieldConfig,
	FieldGroup,
	type FieldValues,
	Form,
	FormField,
	useForm,
} from "@invana/forms";
import {
	Button,
	Dialog,
	DialogContent,
	DialogDescription,
	DialogFooter,
	DialogHeader,
	DialogTitle,
} from "@invana/ui";
import { useState } from "react";
import { ErrorAlert } from "@/app/states";
import { type AdminUser, changeUser, createUser } from "./queries";

const MIN_PASSWORD = 12;

const NEW_USER_FIELDS: FieldConfig[] = [
	{
		name: "username",
		type: "text",
		label: "Username",
		autoComplete: "off",
		colSpan: 2,
	},
	{
		name: "email",
		type: "text",
		label: "Email",
		autoComplete: "off",
		colSpan: 2,
	},
	{
		name: "displayName",
		type: "text",
		label: "Display name",
		description: "Defaults to the username.",
		rules: { maxLength: { value: 80, message: "At most 80 characters." } },
		colSpan: 2,
	},
	{
		name: "password",
		type: "password",
		label: "Starting password",
		placeholder: `At least ${MIN_PASSWORD} characters`,
		autoComplete: "new-password",
		colSpan: 2,
	},
	{
		name: "admin",
		type: "boolean",
		control: "checkbox",
		label: "Make platform admin",
		colSpan: 2,
	},
];

const PASSWORD_FIELDS: FieldConfig[] = [
	{
		name: "password",
		type: "password",
		label: "New password",
		placeholder: `At least ${MIN_PASSWORD} characters`,
		autoComplete: "new-password",
		colSpan: 2,
	},
];

export function NewUserDialog({
	onClose,
	onDone,
}: {
	onClose: () => void;
	onDone: () => void;
}) {
	const form = useForm<FieldValues>({
		defaultValues: {
			user: {
				username: "",
				email: "",
				displayName: "",
				password: "",
				admin: false,
			},
		},
	});
	const { username, email, displayName, password, admin } = form.watch(
		"user",
	) as {
		username: string;
		email: string;
		displayName: string;
		password: string;
		admin: boolean;
	};
	const [error, setError] = useState<unknown>(null);
	const [saving, setSaving] = useState(false);
	const ready =
		username.trim() !== "" &&
		email.trim() !== "" &&
		password.length >= MIN_PASSWORD;

	const submit = form.handleSubmit(async () => {
		if (!ready) return;
		setSaving(true);
		setError(null);
		try {
			await createUser({
				username: username.trim().toLowerCase(),
				email: email.trim().toLowerCase(),
				...(displayName.trim() && { display_name: displayName.trim() }),
				is_platform_admin: admin,
				password,
			});
			onDone();
			onClose();
		} catch (e) {
			setError(e);
		} finally {
			setSaving(false);
		}
	});

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent>
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>New user</DialogTitle>
								<DialogDescription>
									Give them the starting password outside Invana. They choose
									their own at their first sign-in.
								</DialogDescription>
							</DialogHeader>
							<FormField.ObjectField
								control={form.control}
								name="user"
								fields={NEW_USER_FIELDS}
								labelPosition="top"
								columns={2}
							/>
							{error !== null && (
								<ErrorAlert error={error} title="The user wasn't created" />
							)}
							<DialogFooter>
								<Button type="button" variant="ghost" onClick={onClose}>
									Cancel
								</Button>
								<Button type="submit" disabled={!ready || saving}>
									Create user
								</Button>
							</DialogFooter>
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}

export function PasswordDialog({
	user,
	onClose,
	onDone,
}: {
	user: AdminUser;
	onClose: () => void;
	onDone: () => void;
}) {
	const form = useForm<FieldValues>({
		defaultValues: { reset: { password: "" } },
	});
	const password = (form.watch("reset.password") as string) ?? "";
	const [error, setError] = useState<unknown>(null);
	const [saving, setSaving] = useState(false);
	const ready = password.length >= MIN_PASSWORD;

	const submit = form.handleSubmit(async () => {
		if (!ready) return;
		setSaving(true);
		setError(null);
		try {
			await changeUser(user.id, { password });
			onDone();
			onClose();
		} catch (e) {
			setError(e);
		} finally {
			setSaving(false);
		}
	});

	return (
		<Dialog open onOpenChange={(open) => !open && onClose()}>
			<DialogContent>
				<Form {...form}>
					<form onSubmit={submit}>
						<FieldGroup>
							<DialogHeader>
								<DialogTitle>Set a password for {user.username}</DialogTitle>
								<DialogDescription>
									Their other sessions end, and they must choose their own
									password at their next sign-in. Their API keys keep working.
								</DialogDescription>
							</DialogHeader>
							<FormField.ObjectField
								control={form.control}
								name="reset"
								fields={PASSWORD_FIELDS}
								labelPosition="top"
								columns={2}
							/>
							{error !== null && (
								<ErrorAlert error={error} title="The password wasn't set" />
							)}
							<DialogFooter>
								<Button type="button" variant="ghost" onClick={onClose}>
									Cancel
								</Button>
								<Button type="submit" disabled={!ready || saving}>
									Set password
								</Button>
							</DialogFooter>
						</FieldGroup>
					</form>
				</Form>
			</DialogContent>
		</Dialog>
	);
}
