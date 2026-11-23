/** Settings, in a modal opened from the user menu. One tab for now: Connections. */
import {
	Dialog,
	DialogContent,
	DialogDescription,
	DialogHeader,
	DialogTitle,
	Tabs,
	TabsContent,
	TabsList,
	TabsTrigger,
} from "@invana/ui";
import { useNavigate } from "react-router";
import { ConnectionsTab } from "@/connections/ConnectionsTab";

export function SettingsModal({
	open,
	onOpenChange,
}: {
	open: boolean;
	onOpenChange: (open: boolean) => void;
}) {
	const navigate = useNavigate();
	return (
		<Dialog open={open} onOpenChange={onOpenChange}>
			<DialogContent className="max-w-4xl">
				<DialogHeader>
					<DialogTitle>Settings</DialogTitle>
					<DialogDescription>How this Invana is set up.</DialogDescription>
				</DialogHeader>
				<Tabs defaultValue="connections">
					<TabsList>
						<TabsTrigger value="connections">Connections</TabsTrigger>
					</TabsList>
					<TabsContent value="connections" className="pt-4">
						<ConnectionsTab
							onOpen={(connection) => {
								onOpenChange(false);
								navigate(`/connections/${connection.id}`);
							}}
						/>
					</TabsContent>
				</Tabs>
			</DialogContent>
		</Dialog>
	);
}
