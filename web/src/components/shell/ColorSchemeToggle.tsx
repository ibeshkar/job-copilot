// What: switches between the light and the dark colour scheme.

"use client";

import { ActionIcon, useComputedColorScheme, useMantineColorScheme } from "@mantine/core";
import { IconMoon, IconSun } from "@tabler/icons-react";

import { Icon } from "../Icon";

import classes from "./shell.module.css";

export function ColorSchemeToggle() {
  const { setColorScheme } = useMantineColorScheme();
  // "light" on the server and during hydration; the real value arrives right after.
  const current = useComputedColorScheme("light", { getInitialValueInEffect: true });
  const next = current === "dark" ? "light" : "dark";
  return (
    <ActionIcon
      variant="subtle"
      className={classes.headerIcon}
      size="lg"
      radius="xl"
      onClick={() => setColorScheme(next)}
      aria-label={`Switch to ${next} theme`}
    >
      <Icon icon={current === "dark" ? IconSun : IconMoon} />
    </ActionIcon>
  );
}
