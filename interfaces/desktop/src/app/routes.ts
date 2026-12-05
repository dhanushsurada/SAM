import type { FC } from "react";
import {
  FiHome,
  FiMessageSquare,
  FiCheckSquare,
  FiSmartphone,
  FiDatabase,
  FiUser,
  FiZap,
  FiCpu,
  FiMousePointer,
  FiActivity,
  FiSettings,
  FiKey,
  FiShield,
  FiBox,
  FiFolder,
  FiWifi,
} from "react-icons/fi";

export type SamIcon = FC<{ className?: string; size?: number | string }>;

export type NavGroup = "assistant" | "core" | "workspaces" | "understanding" | "system" | "settings";

export interface RouteMeta {
  path: string;
  label: string;
  icon: SamIcon;
  group: NavGroup;
  category: string;
  description: string;
  /** Secondary inspection/system routes live inside the collapsible "More" section so the sidebar stays calm and uncluttered. */
  advanced?: boolean;
}

export const GROUP_LABELS: Record<Exclude<NavGroup, "settings">, string> = {
  assistant: "Workspace",
  core: "AI & Models",
  workspaces: "Devices & Data",
  understanding: "Personalization",
  system: "System",
};

// Order here is render order, both in the sidebar and in route registration.
export const ROUTES: RouteMeta[] = [
  {
    path: "/",
    label: "Home",
    icon: FiHome,
    group: "assistant",
    category: "Overview",
    description:
      "Ask SAM anything, run quick actions, view your daily briefing, and monitor active tasks.",
  },
  {
    path: "/chat",
    label: "Chat",
    icon: FiMessageSquare,
    group: "assistant",
    category: "Conversational",
    description:
      "Fast conversational assistant with persistent multi-turn memory, project context, and voice playback.",
  },
  {
    path: "/tasks",
    label: "Tasks",
    icon: FiCheckSquare,
    group: "assistant",
    category: "Execution",
    description:
      "Task console: follow live execution steps, cancel active runs, edit prompts, or retry completed tasks.",
  },
  {
    path: "/projects",
    label: "Projects",
    icon: FiFolder,
    group: "assistant",
    category: "Workspaces",
    description: "Manage dedicated project folders, custom system prompts, and task context.",
  },
  {
    path: "/brain",
    label: "Models",
    icon: FiCpu,
    group: "core",
    category: "Local Reasoning",
    description: "Choose your active Ollama model, configure cloud API fallbacks, and pull new releases.",
  },
  {
    path: "/connect",
    label: "Connect & Bridges",
    icon: FiWifi,
    group: "workspaces",
    category: "Cross-Device",
    description: "Connect your Android phone, WhatsApp, Telegram bot, iPhone Siri Shortcuts, and shared clipboard.",
  },
  {
    path: "/plugins",
    label: "Integrations",
    icon: FiBox,
    group: "workspaces",
    category: "MCP Extensions",
    description: "Connect external tools like GitHub, Slack, Postgres, and local filesystem via MCP.",
  },
  {
    path: "/memory",
    label: "Memory",
    icon: FiDatabase,
    group: "workspaces",
    category: "Persistent Memory",
    description: "Browse and search SAM's stored memories and conversation context.",
  },
  // ─── Collapsible "More tools" (cleanly tucked away unless needed) ──────
  {
    path: "/founder-mode",
    label: "Preferences",
    icon: FiUser,
    group: "understanding",
    category: "Executive Alignment",
    description: "Saved rules, preferences, and feedback that guide how SAM responds.",
    advanced: true,
  },
  {
    path: "/skills",
    label: "Skills",
    icon: FiZap,
    group: "understanding",
    category: "Execution Skills",
    description: "Compiled skills and quick-execution workflows.",
    advanced: true,
  },
  {
    path: "/hands",
    label: "Capabilities",
    icon: FiMousePointer,
    group: "core",
    category: "Desktop Control",
    description: "How SAM interacts with your computer: desktop control, vision, browser, terminal, and verification.",
    advanced: true,
  },
  {
    path: "/iqoo",
    label: "Mobile Gateway",
    icon: FiSmartphone,
    group: "system",
    category: "Mobile Companion",
    description: "Phone-to-PC gateway health monitor and remote task stream.",
    advanced: true,
  },
  {
    path: "/diagnostics",
    label: "Diagnostics",
    icon: FiActivity,
    group: "system",
    category: "System Integrity",
    description: "Live health checks and dependency diagnostics for every SAM subsystem.",
    advanced: true,
  },
  {
    path: "/permissions",
    label: "Permissions",
    icon: FiShield,
    group: "system",
    category: "Host Sandboxing",
    description: "System sandbox permissions, macOS accessibility, screen capture, and host access controls.",
    advanced: true,
  },
  {
    path: "/licensing",
    label: "Licensing",
    icon: FiKey,
    group: "system",
    category: "Licensing & Tier",
    description: "License status and feature tier configuration.",
    advanced: true,
  },
  {
    path: "/settings",
    label: "Settings",
    icon: FiSettings,
    group: "settings",
    category: "Configuration",
    description: "General, model, voice, memory, runtime, and privacy configuration.",
  },
];

export function findRoute(pathname: string): RouteMeta | undefined {
  return ROUTES.find((r) => r.path === pathname);
}
