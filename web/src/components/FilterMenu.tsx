// What: the outlined chips beside a page's tabs that open a filter panel (<FilterMenu>) or a
//       sort menu (<SortMenu>).
// Why: the board and Find jobs filter and sort the same way: one quiet control each, right
//      aligned, that says when something is active. The filter panel holds form controls
//      (checkboxes, a search box), so it is a popover dialog, not a menu; the sort choice is a
//      radio group in the same kind of popover that closes on a choice. Both work with the
//      keyboard and return focus to their chip.
// Used by: src/features/board/BoardView.tsx, src/features/discovery/SearchBar.tsx and
//          ListingsSplit.tsx (Find jobs).

"use client";

import { Button, Popover, Radio } from "@mantine/core";
import { IconArrowsSort, IconChevronDown, IconFilter, type TablerIcon } from "@tabler/icons-react";
import { useId, useState, type ReactNode } from "react";

import classes from "./FilterMenu.module.css";
import { Icon } from "./Icon";

function ChipLabel({ label, count }: { label: string; count: number }) {
  return (
    <>
      {label}
      {count > 0 ? " " : null}
      {count > 0 ? (
        <span className={classes.count} data-numeric aria-hidden="true">
          {count}
        </span>
      ) : null}
    </>
  );
}

export interface FilterMenuProps {
  /** The chip's text, e.g. "Filter". */
  label?: string;
  /** How many filters are on; shown as a count on the chip. */
  activeCount?: number;
  /** The panel's accessible name, e.g. "Filter applications". */
  title: string;
  /** The controls: checkboxes, a search box. */
  children: ReactNode;
  /** A "Clear filters" action at the bottom of the panel, shown while a filter is on. */
  onClear?: () => void;
  /** The text of the clear action (default "Clear filters"). */
  clearLabel?: string;
  icon?: TablerIcon;
  /** Called when the panel closes (Find jobs applies its search filters then). */
  onClose?: () => void;
  /** The chip's accessible name when it differs from `label` (e.g. it names the choice). */
  ariaLabel?: string;
  /** Panel width in px (default 320). */
  width?: number;
  /** Where the panel opens: under the chip's end (default, for right-aligned chips) or start. */
  position?: "bottom-end" | "bottom-start";
}

export function FilterMenu({
  label = "Filter",
  activeCount = 0,
  title,
  children,
  onClear,
  clearLabel = "Clear filters",
  icon = IconFilter,
  onClose,
  ariaLabel,
  width = 320,
  position = "bottom-end",
}: FilterMenuProps) {
  const titleId = useId();
  return (
    <Popover
      position={position}
      width={width}
      trapFocus
      returnFocus
      withinPortal
      shadow="md"
      onClose={onClose}
    >
      <Popover.Target>
        <Button
          variant="default"
          className={classes.chip}
          data-active={activeCount > 0 || undefined}
          aria-label={ariaLabel ?? (activeCount > 0 ? `${label}, ${activeCount} active` : label)}
          leftSection={<Icon icon={icon} size={20} />}
          rightSection={<Icon icon={IconChevronDown} size={16} />}
        >
          <ChipLabel label={label} count={activeCount} />
        </Button>
      </Popover.Target>
      <Popover.Dropdown role="dialog" aria-labelledby={titleId} className={classes.panel}>
        <p className={classes.panelTitle} id={titleId}>
          {title}
        </p>
        <div className={classes.panelBody}>{children}</div>
        {onClear && activeCount > 0 ? (
          <Button variant="subtle" size="compact-sm" onClick={onClear} className={classes.clear}>
            {clearLabel}
          </Button>
        ) : null}
      </Popover.Dropdown>
    </Popover>
  );
}

export interface SortOption<K extends string> {
  value: K;
  label: string;
}

export interface SortMenuProps<K extends string> {
  options: readonly SortOption<K>[];
  /** The chosen option; null when the order came from elsewhere (e.g. a table header). */
  value: K | null;
  onChange: (value: K) => void;
  label?: string;
  /** Show the chosen option as the chip's text ("Best match") instead of `label`. */
  showValue?: boolean;
}

/** A radio group in a popover: choosing an option sorts at once and closes the panel. */
export function SortMenu<K extends string>({
  options,
  value,
  onChange,
  label = "Sort",
  showValue = false,
}: SortMenuProps<K>) {
  const [opened, setOpened] = useState(false);
  const titleId = useId();
  const current = options.find((option) => option.value === value);
  return (
    <Popover
      opened={opened}
      onChange={setOpened}
      position="bottom-end"
      width={280}
      trapFocus
      returnFocus
      withinPortal
      shadow="md"
    >
      <Popover.Target>
        <Button
          variant="default"
          className={classes.chip}
          leftSection={<Icon icon={IconArrowsSort} size={20} />}
          rightSection={<Icon icon={IconChevronDown} size={16} />}
          aria-label={current ? `${label}: ${current.label}` : label}
          aria-expanded={opened}
          onClick={() => setOpened((open) => !open)}
        >
          {showValue && current ? current.label : label}
        </Button>
      </Popover.Target>
      <Popover.Dropdown role="dialog" aria-labelledby={titleId} className={classes.panel}>
        <Radio.Group
          value={value ?? ""}
          onChange={(picked) => {
            const option = options.find((item) => item.value === picked);
            if (!option) return;
            onChange(option.value);
            setOpened(false);
          }}
          label={<span id={titleId}>{label} by</span>}
          classNames={{ label: classes.panelTitle }}
        >
          <div className={classes.panelBody}>
            {options.map((option) => (
              <Radio
                key={option.value}
                value={option.value}
                label={option.label}
                data-autofocus={option.value === value || undefined}
              />
            ))}
          </div>
        </Radio.Group>
      </Popover.Dropdown>
    </Popover>
  );
}
