// What: the switches for the tools the copilot may use in this chat.
// Why: which tools exist, which are usable on this server and which are on is the server's
//      answer (GET /settings/tools); the page only reflects it. Changing a switch is saved on
//      the server and the list is redrawn from what the server answered. A tool that asks
//      before it acts still asks when it is switched on: a switch never skips an approval.
// Used by: Conversation.

"use client";

import { Switch } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { ErrorAlert, Icon } from "@/components";
import type { ApiError } from "@/lib/api";

import { chatKeys, saveChatTools, type ChatTool } from "./api";
import classes from "./chat.module.css";
import { plainToolLabel, toolIcon } from "./toolNames";

export interface ToolTogglesProps {
  tools: ChatTool[] | undefined;
  /** Why the list could not be loaded. */
  loadError?: ApiError | null;
  onRetryLoad?: () => void;
  /** True while a turn is running: switches apply from the next message. */
  disabled?: boolean;
}

/** The names of the switches that are on and usable: what a message is sent with. */
export function enabledToolNames(tools: ChatTool[] | undefined): string[] | undefined {
  return tools?.filter((tool) => tool.enabled && tool.available).map((tool) => tool.name);
}

export function ToolToggles({
  tools,
  loadError = null,
  onRetryLoad,
  disabled = false,
}: ToolTogglesProps) {
  const queryClient = useQueryClient();
  const save = useMutation<ChatTool[], ApiError, string[]>({
    mutationFn: saveChatTools,
    onSuccess: (saved) => queryClient.setQueryData(chatKeys.tools, saved),
  });

  const usable = tools?.filter((tool) => tool.available) ?? [];
  const on = usable.filter((tool) => tool.enabled).length;

  const toggle = (name: string, checked: boolean): void => {
    if (!tools) return;
    const enabled = tools
      .filter((tool) => (tool.name === name ? checked : tool.enabled))
      .map((tool) => tool.name);
    save.mutate(enabled);
  };

  return (
    <details className={classes.toolToggles} data-testid="tool-toggles">
      <summary>
        Tools the copilot may use
        {tools ? (
          <span className={classes.muted}>
            {" "}
            — {on} of {usable.length} on
          </span>
        ) : loadError ? (
          // The panel is closed by default: say here that it needs attention.
          <span className={classes.muted}> — couldn&apos;t load</span>
        ) : null}
      </summary>
      <div className={classes.toolTogglesBody}>
        <ErrorAlert
          error={loadError}
          title="Couldn't load the tool switches"
          onRetry={onRetryLoad}
        />
        <ErrorAlert error={save.error} title="Couldn't save the switch" />
        {tools ? (
          <ul className={classes.toggleList}>
            {tools.map((tool) => (
              <li key={tool.name}>
                <Switch
                  label={
                    <span className={classes.toggleLabel}>
                      <Icon icon={toolIcon(tool.name)} size={16} />
                      {plainToolLabel(tool.label)}
                    </span>
                  }
                  description={
                    <>
                      {tool.description}
                      {tool.needs_approval
                        ? " Asks you before it opens a new link or changes the board."
                        : ""}
                      {!tool.available ? " Not available on this server." : ""}
                    </>
                  }
                  checked={tool.enabled && tool.available}
                  disabled={!tool.available || disabled || save.isPending}
                  onChange={(event) => toggle(tool.name, event.currentTarget.checked)}
                />
              </li>
            ))}
          </ul>
        ) : loadError ? null : (
          <p className={classes.muted} role="status">
            Loading the tool switches…
          </p>
        )}
        <p className={classes.muted}>
          Switching a tool on never skips its approval. Changes apply from your next message.
        </p>
      </div>
    </details>
  );
}
