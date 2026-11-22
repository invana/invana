/** The signed-in home. Pages arrive with the blocks that build them. */

import { Card, CardDescription, CardHeader, CardTitle } from "@invana/ui";
import { useAuth } from "@invana-studio/auth";

export function Home() {
	const { user } = useAuth();
	return (
		<div className="flex h-full items-center justify-center p-4">
			<Card className="w-full max-w-md">
				<CardHeader>
					<CardTitle>Welcome, {user?.display_name}</CardTitle>
					<CardDescription>
						You are signed in. Your graphs and projects will appear here.
					</CardDescription>
				</CardHeader>
			</Card>
		</div>
	);
}
