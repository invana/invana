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
	TabbedPanel,
} from "@invana/ui";
import { Container, Terminal } from "lucide-react";

export type HelpTopic = "account" | "password";

const TOPICS: Record<
	HelpTopic,
	{ title: string; description: string; command: string; after: string }
> = {
	account: {
		title: "Need an account?",
		description:
			"Accounts are created by an operator with access to the engine. Ask them to run:",
		command: "invana users create --username <name> --email <email>",
		after:
			"Add --role modeller or --role admin for those roles. The password is prompted for, twice.",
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
		<pre className="rounded-md border border-border bg-muted p-3 font-mono break-all whitespace-pre-wrap">
			{text}
		</pre>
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
					<TabbedPanel
						className="w-full min-w-0 overflow-hidden rounded-md border border-border"
						defaultTab="cli"
						tabs={[
							{
								value: "cli",
								label: "Command line",
								icon: Terminal,
								content: (
									<div className="space-y-3 p-4">
										<p className="text-muted-foreground">
											On the machine running the engine:
										</p>
										<Command text={content.command} />
										<p className="text-muted-foreground">{content.after}</p>
									</div>
								),
							},
							{
								value: "docker",
								label: "Docker",
								icon: Container,
								content: (
									<div className="space-y-3 p-4">
										<p className="text-muted-foreground">
											When the engine runs in a container, run it inside:
										</p>
										<Command
											text={`docker exec -it <container> ${content.command}`}
										/>
										<p className="text-muted-foreground">{content.after}</p>
									</div>
								),
							},
						]}
					/>
				</DialogContent>
			)}
		</Dialog>
	);
}
