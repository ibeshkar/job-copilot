// What: the account menu in the header: who is signed in, Settings, Sign out.

"use client";

import { Menu, UnstyledButton, VisuallyHidden } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { IconChevronDown, IconLogout, IconSettings } from "@tabler/icons-react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { useSignOut, useUser } from "@/hooks/useSession";
import { LOGIN_PATH } from "@/lib/routes";

import classes from "./shell.module.css";

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const letters = parts.length > 1 ? [parts[0], parts[parts.length - 1]] : [parts[0]];
  return (
    letters
      .map((part) => Array.from(part ?? "")[0] ?? "")
      .join("")
      .toUpperCase() || "?"
  );
}

export function UserMenu() {
  const user = useUser();
  const router = useRouter();
  const signOut = useSignOut({
    onSignedOut: () => {
      // A full navigation: nothing of the signed-in app stays in memory.
      window.location.assign(LOGIN_PATH);
    },
  });
  const name = user.display_name || user.email;

  return (
    <Menu position="bottom-end" width={240} withinPortal>
      <Menu.Target>
        <UnstyledButton className={classes.userButton} data-testid="user-menu">
          <span className={classes.avatar} aria-hidden="true">
            {initials(name)}
          </span>
          <VisuallyHidden>Account menu for </VisuallyHidden>
          <span className={classes.userName}>{name}</span>
          <IconChevronDown size={14} aria-hidden="true" className="mantine-visible-from-sm" />
        </UnstyledButton>
      </Menu.Target>
      <Menu.Dropdown>
        <Menu.Label>Signed in as {user.email}</Menu.Label>
        <Menu.Item
          component={Link}
          href="/settings"
          leftSection={<IconSettings size={16} aria-hidden="true" />}
        >
          Settings
        </Menu.Item>
        <Menu.Divider />
        <Menu.Item
          leftSection={<IconLogout size={16} aria-hidden="true" />}
          disabled={signOut.isPending}
          closeMenuOnClick={false}
          onClick={() =>
            signOut.mutate(undefined, {
              onError: (error) => {
                notifications.show({
                  color: "red",
                  title: "Couldn't sign out",
                  message: error.message,
                });
                router.refresh();
              },
            })
          }
        >
          {signOut.isPending ? "Signing out…" : "Sign out"}
        </Menu.Item>
      </Menu.Dropdown>
    </Menu>
  );
}
