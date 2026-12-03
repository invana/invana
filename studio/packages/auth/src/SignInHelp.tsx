/**
 * Help for people who cannot sign in. Invana has no public sign-up and no
 * email reset: an operator creates accounts and resets passwords with the
 * `invana` command on the engine, so the dialogs show those commands.
 */
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogHeader,
	DialogTitle,
} from "@invana/ui";
import { Container, Terminal } from "lucide-react";

export type HelpTopic = "account" | "password";

const TOPICS: Record<
	HelpTopic,
	{ title: string; description: string; command: string; after: string }
> = {
	account: {
		title: "Create an account",
		description:
			"Accounts are created by an operator with access to the engine. Ask them to run:",
		command: "invana users create --username <name> --email <email>",
		after:
			"The password is prompted for, twice. You choose your own at first sign-in.",
	},
	password: {
		title: "Forgot your password?",
		description:
			"There is no email reset. An operator with access to the engine sets a new one:",
		command: "invana users set-password --username <name>",
		after: "The new password is prompted for, twice.",
	},
};

function Command({ text }: { text: string }) {
	return (
		<pre className="rounded-md bg-muted p-4 font-mono break-words whitespace-pre-wrap">
			{text}
		</pre>
	);
}

/** The command two ways: on the engine's machine, and inside its container. */
function Ways({ command, after }: { command: string; after: string }) {
	return (
		<div className="mt-2 space-y-6">
			<section className="space-y-2">
				<h3 className="flex items-center gap-2 font-semibold">
					<Terminal aria-hidden className="size-4 text-muted-foreground" />
					Command line
				</h3>
				<Command text={command} />
			</section>
			<section className="space-y-2">
				<h3 className="flex items-center gap-2 font-semibold">
					<Container aria-hidden className="size-4 text-muted-foreground" />
					Docker
				</h3>
				<Command text={`docker exec -it <container> ${command}`} />
			</section>
			<p className="text-muted-foreground">{after}</p>
		</div>
	);
}

export function SignInHelp({
	topic,
	onClose,
}: {
	topic: HelpTopic | null;
	onClose: () => void;
}) {
	const content = topic ? TOPICS[topic] : null;
	return (
		<Dialog open={content !== null} onOpenChange={(open) => !open && onClose()}>
			{content && (
				<DialogContent className="max-w-2xl">
					<DialogHeader>
						<DialogTitle>{content.title}</DialogTitle>
						<DialogDescription>{content.description}</DialogDescription>
					</DialogHeader>
					<Ways command={content.command} after={content.after} />
				</DialogContent>
			)}
		</Dialog>
	);
}
