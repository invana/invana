/// <reference path="./assets.d.ts" />
/**
 * The logo of each connector, by its `kind`, bundled with Studio.
 *
 * The sign-in page uses them because it runs before the engine will serve
 * anything; the connection screens use them first and fall back to the icon the
 * engine sends, so a connector not listed here still shows its own mark. Each
 * file is a copy of the icon beside that connector's manifest.
 */
import anthropic from "./icons/anthropic.svg";
import arcadedb from "./icons/arcadedb.png";
import claudeAgentSdk from "./icons/claude-agent-sdk.svg";
import email from "./icons/email.svg";
import janusgraph from "./icons/janusgraph.svg";
import lmstudio from "./icons/lmstudio.png";
import mcpServer from "./icons/mcp-server.svg";
import memgraph from "./icons/memgraph.png";
import neo4j from "./icons/neo4j.png";
import ollama from "./icons/ollama.svg";
import openaiCompatible from "./icons/openai-compatible.svg";
import postgres from "./icons/postgres.svg";
import s3 from "./icons/s3.svg";
import tavily from "./icons/tavily.svg";
import timescaledb from "./icons/timescaledb.svg";
import tinkergraph from "./icons/tinkergraph.png";
import webhook from "./icons/webhook.svg";

const ICONS: Record<string, string> = {
	anthropic,
	arcadedb,
	"claude-agent-sdk": claudeAgentSdk,
	email,
	janusgraph,
	lmstudio,
	"mcp-server": mcpServer,
	memgraph,
	neo4j,
	ollama,
	"openai-compatible": openaiCompatible,
	postgres,
	s3,
	tavily,
	timescaledb,
	tinkergraph,
	webhook,
};

/** The bundled logo for a connector kind, else `fallback` (the engine's icon). */
export function connectorIcon(
	kind: string | undefined,
	fallback?: string | null,
): string | undefined {
	return (kind && ICONS[kind]) || fallback || undefined;
}
