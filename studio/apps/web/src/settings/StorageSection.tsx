/**
 * Settings › Storage: the `s3` connection Invana keeps its own files in, such as
 * uploads. Admins pick one, or none; everyone sees which it is. Who may upload,
 * download or discard is that connection's own file tools, on its Tools tab.
 */
import { RichSelect, SectionHeader } from "@invana/ui";
import { useRole } from "@invana-studio/auth";
import { HardDrive } from "lucide-react";
import { ErrorAlert, Loading } from "@/app/states";
import { useSetStorage, useStorage } from "@/graphdata/queries";

const NONE = "";

export function StorageSection() {
	const { isAdmin } = useRole();
	const storage = useStorage();
	const pick = useSetStorage();
	const found = storage.data;

	return (
		<div className="flex flex-col gap-4">
			<SectionHeader title="Storage" />
			<p className="text-muted-foreground">
				Where Invana keeps its own files: every upload a load reads. Its file
				tools decide who may upload, download or discard.
			</p>
			{storage.isPending && <Loading />}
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
				<ErrorAlert
					error={storage.error ?? pick.error}
					title="Storage didn't save"
				/>
			)}
		</div>
	);
}
