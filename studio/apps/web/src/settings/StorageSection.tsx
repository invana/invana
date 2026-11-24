/**
 * Settings › Storage: the `s3` connection Invana keeps its own files in, such as
 * uploads. Admins pick one, or none; everyone sees which it is. Who may upload,
 * download or discard is that connection's own file tools, on its Tools tab.
 */
import { RichSelect, Spinner } from "@invana/ui";
import { problemMessage } from "@invana-studio/api-client";
import { useRole } from "@invana-studio/auth";
import { HardDrive } from "lucide-react";
import { useSetStorage, useStorage } from "@/graphdata/queries";

const NONE = "";

export function StorageSection() {
	const { isAdmin } = useRole();
	const storage = useStorage();
	const pick = useSetStorage();
	const found = storage.data;

	return (
		<div className="flex flex-col gap-4">
			<p className="text-muted-foreground">
				Where Invana keeps its own files: every upload a load reads. Its file
				tools decide who may upload, download or discard.
			</p>
			{storage.isPending && <Spinner />}
			{found && (
				<RichSelect
					label="Storage"
					triggerAriaLabel="Storage connection"
					triggerIcon={HardDrive}
					value={found.connection?.id ?? NONE}
					options={[
						{ value: NONE, label: "None", description: "Uploads are refused" },
						...found.choices.map((c) => ({
							value: c.id,
							label: c.name,
							description: "s3",
						})),
					]}
					onChange={(v) => isAdmin && pick.mutate((v as string) || null)}
					tooltip={isAdmin ? undefined : "Admins pick the storage connection"}
				/>
			)}
			{found && !found.connection && (
				<p className="text-warning text-sm">
					No connection is picked, so files cannot be uploaded; loads from a
					connection's dataset still work.
				</p>
			)}
			{(storage.error || pick.error) && (
				<p role="alert" className="text-destructive text-sm">
					{problemMessage(storage.error ?? pick.error)}
				</p>
			)}
		</div>
	);
}
